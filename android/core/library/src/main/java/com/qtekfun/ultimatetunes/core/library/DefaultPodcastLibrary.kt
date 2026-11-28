// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.library

import com.qtekfun.ultimatetunes.core.api.PodcastsApi
import com.qtekfun.ultimatetunes.core.api.ServerConfig
import com.qtekfun.ultimatetunes.core.api.ServerConfigSource
import com.qtekfun.ultimatetunes.core.api.TunesResult
import com.qtekfun.ultimatetunes.core.api.model.CoverArtId
import com.qtekfun.ultimatetunes.core.api.model.EpisodeId
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgress
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgressUpdate
import com.qtekfun.ultimatetunes.core.api.model.EpisodeState
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisode
import com.qtekfun.ultimatetunes.core.api.model.PodcastFollow
import com.qtekfun.ultimatetunes.core.api.model.PodcastShow
import com.qtekfun.ultimatetunes.core.api.model.PodcastShowId
import com.qtekfun.ultimatetunes.core.library.db.CatalogDatabase
import com.qtekfun.ultimatetunes.core.library.db.PodcastEpisodeEntity
import com.qtekfun.ultimatetunes.core.library.db.PodcastProgressEntity
import com.qtekfun.ultimatetunes.core.library.db.PodcastShowEntity
import com.qtekfun.ultimatetunes.core.library.db.PodcastStateEntity
import java.time.Clock
import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Episodes read per followed show: the older ones are paged online. */
private const val EPISODES_PER_SHOW = 30
private const val IN_PROGRESS = 50
private const val NEW_SHOWN = 50

/** The most the server takes in one batch, and the longest position it accepts. */
private const val BATCH = 200
private const val MAX_POSITION_MS = 86_400_000L

private data class Stored(
    val shows: List<PodcastShowEntity>,
    val episodes: List<PodcastEpisodeEntity>,
    val progress: Map<String, PodcastProgressEntity>
) {
    fun episode(row: PodcastEpisodeEntity) = row.toModel(progress[row.id])
}

/** What one sync read from the server. */
private class Read(
    val shows: List<PodcastShow>,
    val episodes: List<PodcastEpisode>,
    val progress: List<EpisodeProgress>,
    val syncedAt: Instant
)

private fun <T> TunesResult<T>.orNull(): T? = (this as? TunesResult.Success)?.value

@Suppress("TooManyFunctions") // The interface plus the steps of a sync.
internal class DefaultPodcastLibrary(
    private val api: PodcastsApi,
    database: CatalogDatabase,
    private val syncer: CatalogSyncer,
    private val configSource: ServerConfigSource,
    private val clock: Clock,
    private val holdChanges: suspend () -> Boolean = { false }
) : PodcastLibrary {
    private val dao = database.podcasts()
    private val catalog = database.sync()
    private val running = Mutex()

    private val stored: Flow<Stored> = combine(
        configSource.config,
        database.browse().meta(),
        dao.shows(),
        dao.episodes(),
        dao.progress()
    ) { config, meta, shows, episodes, progress ->
        val mine = config != null && meta?.verifiedFor == fingerprintOf(config)
        if (mine) {
            Stored(shows, episodes, progress.associateBy { it.episodeId })
        } else {
            Stored(emptyList(), emptyList(), emptyMap())
        }
    }

    override fun followedShows(): Flow<List<PodcastShow>> =
        stored.view { all -> all.shows.map { it.toModel() } }

    override fun episodes(showId: PodcastShowId): Flow<List<PodcastEpisode>> = stored.view { all ->
        all.episodes.filter { it.showId == showId.value }.map(all::episode)
    }

    override fun newEpisodes(): Flow<List<PodcastEpisode>> = stored.view { all ->
        val followed = all.shows.mapTo(HashSet()) { it.id }
        all.episodes
            .filter { it.showId in followed && all.progress[it.id]?.played != true }
            .take(NEW_SHOWN)
            .map(all::episode)
    }

    override fun inProgress(): Flow<List<PodcastEpisode>> = stored.view { all ->
        all.episodes
            .mapNotNull { row ->
                val at = all.progress[row.id]
                at?.takeIf { !it.played && it.positionMs > 0 }?.let { row to it.changedAt }
            }
            .sortedByDescending { it.second }
            .map { all.episode(it.first) }
    }

    private fun <T> Flow<Stored>.view(select: (Stored) -> T): Flow<T> =
        combine(this) { select(it.single()) }.distinctUntilChanged()

    override suspend fun saveProgress(
        episodeId: EpisodeId,
        positionMs: Long,
        played: Boolean,
        keep: Boolean?
    ) {
        syncer.writeIfOwned {
            val old = dao.progressOf(episodeId.value)
            dao.putProgress(
                PodcastProgressEntity(
                    episodeId = episodeId.value,
                    positionMs = positionMs.coerceIn(0, MAX_POSITION_MS),
                    played = played,
                    keep = keep ?: old?.keep ?: false,
                    // Always newer than what it replaces, even if the clock went back.
                    changedAt = maxOf(clock.millis(), (old?.changedAt ?: 0) + 1),
                    dirty = true,
                    keepDirty = keep != null || old?.keepDirty == true
                )
            )
        }
    }

    override suspend fun send(): Boolean = running.withLock {
        owner()?.let { sendFrom(it) } ?: false
    }

    override suspend fun sync(): Boolean = running.withLock {
        // The library sync is what says whose catalog this is.
        syncer.syncIfStale()
        val config = owner() ?: return@withLock false
        val sent = sendFrom(config)
        val read = read() ?: return@withLock false
        write(config) { store(read) } && sent
    }

    /** The current connection, when the stored catalog is its own. */
    private suspend fun owner(): ServerConfig? = configSource.config.value
        ?.takeIf { catalog.meta()?.verifiedFor == fingerprintOf(it) }

    /** Writes only while [config] is still the connection; false otherwise. */
    private suspend fun write(config: ServerConfig, block: suspend () -> Unit): Boolean {
        var done = false
        syncer.writeIfOwned {
            if (configSource.config.value == config) {
                block()
                done = true
            }
        }
        return done
    }

    @Suppress("ReturnCount") // Held, done, refused or disconnected.
    private suspend fun sendFrom(config: ServerConfig): Boolean {
        if (holdChanges()) return dao.unsent(1).isEmpty()
        while (true) {
            val batch = dao.unsent(BATCH)
            if (batch.isEmpty()) return true
            val answer = api.putEpisodeProgress(batch.map { it.toUpdate() }).orNull()
                ?: return false
            val held = answer.items.associateBy { it.episodeId.value }
            val unknown = answer.unknown.mapTo(HashSet()) { it.value }
            val written = write(config) {
                batch.forEach { sent ->
                    // Changed again meanwhile: it stays to be sent.
                    if (dao.progressOf(sent.episodeId)?.changedAt != sent.changedAt) return@forEach
                    val server = held[sent.episodeId]
                    when {
                        sent.episodeId in unknown -> dao.deleteProgress(sent.episodeId)
                        server != null -> dao.putProgress(server.toEntity())
                        else -> dao.putProgress(sent.copy(dirty = false, keepDirty = false))
                    }
                }
            }
            if (!written) return false
        }
    }

    /** Everything the sync needs, or null: a failed call changes nothing. */
    @Suppress("ReturnCount") // One per call that can fail.
    private suspend fun read(): Read? {
        val shows = api.followedShows().orNull() ?: return null
        val episodes = mutableListOf<PodcastEpisode>()
        for (show in shows) {
            val page = api.showEpisodes(show.id, 0, EPISODES_PER_SHOW).orNull() ?: return null
            episodes += page.episodes
        }
        episodes += api.episodesInProgress(IN_PROGRESS).orNull() ?: return null
        val since = dao.state()?.progressSince?.let(Instant::ofEpochMilli)
        var page = api.episodeProgress(since = since).orNull() ?: return null
        val syncedAt = page.syncedAt
        val progress = page.items.toMutableList()
        while (page.nextCursor != null) {
            page = api.episodeProgress(since, page.nextCursor).orNull() ?: return null
            progress += page.items
        }
        return Read(shows, episodes.distinctBy { it.id }, progress, syncedAt)
    }

    private suspend fun store(read: Read) {
        dao.deleteShows()
        dao.deleteEpisodes()
        dao.insertShows(read.shows.mapIndexed { index, show -> show.toEntity(index) })
        dao.insertEpisodes(read.episodes.map { it.toEntity() })
        (read.episodes.mapNotNull { it.progress } + read.progress).forEach { remote ->
            val local = dao.progressOf(remote.episodeId.value)
            val newerHere = local != null && local.changedAt > remote.changedAt.toEpochMilli()
            if (!newerHere) dao.putProgress(remote.toEntity())
        }
        dao.putState(PodcastStateEntity(progressSince = read.syncedAt.toEpochMilli()))
    }
}

private fun PodcastShow.toEntity(position: Int) = PodcastShowEntity(
    id = id.value,
    title = title,
    author = author,
    description = description,
    coverArt = coverArt.value,
    speed = follow?.speed ?: 1.0,
    autoDownload = follow?.autoDownload ?: false,
    followedAt = follow?.followedAt?.toEpochMilli() ?: 0,
    position = position
)

private fun PodcastShowEntity.toModel() = PodcastShow(
    id = PodcastShowId(id),
    source = "youtube",
    title = title,
    author = author,
    description = description,
    coverArt = CoverArtId(coverArt),
    follow = PodcastFollow(speed, autoDownload, Instant.ofEpochMilli(followedAt))
)

private fun PodcastEpisode.toEntity() = PodcastEpisodeEntity(
    id = id.value,
    showId = showId.value,
    showTitle = showTitle,
    title = title,
    coverArt = coverArt.value,
    publishedAt = publishedAt?.toEpochMilli(),
    durationMs = durationMs,
    addedAt = addedAt.toEpochMilli(),
    state = state.name,
    sizeBytes = sizeBytes
)

private fun PodcastEpisodeEntity.toModel(at: PodcastProgressEntity?) = PodcastEpisode(
    id = EpisodeId(id),
    showId = PodcastShowId(showId),
    showTitle = showTitle,
    title = title,
    coverArt = CoverArtId(coverArt),
    publishedAt = publishedAt?.let(Instant::ofEpochMilli),
    durationMs = durationMs,
    addedAt = Instant.ofEpochMilli(addedAt),
    state = EpisodeState.valueOf(state),
    sizeBytes = sizeBytes,
    progress = at?.let {
        EpisodeProgress(
            EpisodeId(id),
            it.positionMs,
            it.played,
            it.keep,
            Instant.ofEpochMilli(it.changedAt)
        )
    }
)

private fun EpisodeProgress.toEntity() = PodcastProgressEntity(
    episodeId = episodeId.value,
    positionMs = positionMs,
    played = played,
    keep = keep,
    changedAt = changedAt.toEpochMilli()
)

private fun PodcastProgressEntity.toUpdate() = EpisodeProgressUpdate(
    episodeId = EpisodeId(episodeId),
    positionMs = positionMs,
    played = played,
    keep = keep.takeIf { keepDirty },
    changedAt = Instant.ofEpochMilli(changedAt)
)
