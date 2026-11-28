// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.library.db

import androidx.room3.Dao
import androidx.room3.Entity
import androidx.room3.Index
import androidx.room3.Insert
import androidx.room3.OnConflictStrategy
import androidx.room3.PrimaryKey
import androidx.room3.Query
import kotlinx.coroutines.flow.Flow

/* The podcast part of the catalog. Instants are epoch milliseconds. */

/** A followed show; `position` is its place in the server's list. */
@Entity(tableName = "podcast_shows")
internal data class PodcastShowEntity(
    @PrimaryKey val id: String,
    val title: String,
    val author: String?,
    val description: String?,
    val coverArt: String,
    val speed: Double,
    val autoDownload: Boolean,
    val followedAt: Long,
    val position: Int
)

@Entity(tableName = "podcast_episodes", indices = [Index("showId")])
internal data class PodcastEpisodeEntity(
    @PrimaryKey val id: String,
    val showId: String,
    val showTitle: String,
    val title: String,
    val coverArt: String,
    val publishedAt: Long?,
    val durationMs: Long?,
    val addedAt: Long,
    /** An `EpisodeState` name. */
    val state: String,
    val sizeBytes: Long?
)

/**
 * Where the user is in an episode. `dirty`: changed on this phone and not sent yet; `keepDirty`:
 * the change includes "keep". Kept apart from the episodes, so a mark outlives their list.
 */
@Entity(tableName = "podcast_progress")
internal data class PodcastProgressEntity(
    @PrimaryKey val episodeId: String,
    val positionMs: Long,
    val played: Boolean,
    val keep: Boolean,
    val changedAt: Long,
    val dirty: Boolean = false,
    val keepDirty: Boolean = false
)

/** One row: the `since` of the next progress sync, as the server gave it. */
@Entity(tableName = "podcast_state")
internal data class PodcastStateEntity(@PrimaryKey val id: Int = 0, val progressSince: Long?)

@Dao
@Suppress("TooManyFunctions") // One statement each.
internal interface PodcastDao {
    @Query("SELECT * FROM podcast_shows ORDER BY position")
    fun shows(): Flow<List<PodcastShowEntity>>

    @Query("SELECT * FROM podcast_episodes ORDER BY addedAt DESC, id DESC")
    fun episodes(): Flow<List<PodcastEpisodeEntity>>

    @Query("SELECT * FROM podcast_progress")
    fun progress(): Flow<List<PodcastProgressEntity>>

    @Query("SELECT * FROM podcast_progress WHERE episodeId = :id")
    suspend fun progressOf(id: String): PodcastProgressEntity?

    @Query("SELECT * FROM podcast_progress WHERE dirty = 1 ORDER BY changedAt LIMIT :limit")
    suspend fun unsent(limit: Int): List<PodcastProgressEntity>

    @Query("SELECT * FROM podcast_state WHERE id = 0")
    suspend fun state(): PodcastStateEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun putState(state: PodcastStateEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun putProgress(row: PodcastProgressEntity)

    @Query("DELETE FROM podcast_progress WHERE episodeId = :id")
    suspend fun deleteProgress(id: String)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertShows(rows: List<PodcastShowEntity>)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertEpisodes(rows: List<PodcastEpisodeEntity>)

    @Query("DELETE FROM podcast_shows")
    suspend fun deleteShows()

    @Query("DELETE FROM podcast_episodes")
    suspend fun deleteEpisodes()
}
