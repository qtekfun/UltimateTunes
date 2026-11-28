// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui.search

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import com.qtekfun.ultimatetunes.R
import com.qtekfun.ultimatetunes.ui.designsystem.ErrorState
import com.qtekfun.ultimatetunes.ui.designsystem.ItemRow
import com.qtekfun.ultimatetunes.ui.designsystem.LoadingState
import com.qtekfun.ultimatetunes.ui.designsystem.MessageState
import com.qtekfun.ultimatetunes.ui.designsystem.SectionHeader
import com.qtekfun.ultimatetunes.ui.model.LoadState
import com.qtekfun.ultimatetunes.ui.navigation.Navigator
import com.qtekfun.ultimatetunes.ui.theme.Dimens

/** Music or podcasts: what the field searches. */
@Composable
internal fun KindChips(podcasts: Boolean, onPodcasts: (Boolean) -> Unit) {
    Row(
        modifier = Modifier.padding(horizontal = Dimens.ScreenMargin),
        horizontalArrangement = Arrangement.spacedBy(Dimens.SpaceS)
    ) {
        FilterChip(
            selected = !podcasts,
            onClick = { onPodcasts(false) },
            label = { Text(stringResource(R.string.search_music)) }
        )
        FilterChip(
            selected = podcasts,
            onClick = { onPodcasts(true) },
            label = { Text(stringResource(R.string.library_podcasts)) },
            modifier = Modifier.testTag(SEARCH_PODCASTS_TAG)
        )
    }
}

internal fun LazyListScope.podcastResults(
    results: LoadState<PodcastHits>?,
    navigator: Navigator,
    onRetry: () -> Unit
) {
    when (results) {
        null -> item {
            MessageState(
                message = stringResource(R.string.search_podcasts_hint),
                icon = R.drawable.ic_search
            )
        }

        LoadState.Loading -> item { LoadingState() }

        is LoadState.Failed -> item { ErrorState(results.error, onRetry) }

        is LoadState.Ready -> hits(results.value, navigator)
    }
}

private fun LazyListScope.hits(found: PodcastHits, navigator: Navigator) {
    if (found.isEmpty) {
        item {
            MessageState(
                message = stringResource(R.string.search_no_results),
                icon = R.drawable.ic_search
            )
        }
        return
    }
    section(R.string.library_podcasts, found.shows, "show", navigator.openShow)
    section(R.string.search_episodes, found.episodes, "episode", navigator.openEpisode)
}

private fun <T> LazyListScope.section(
    title: Int,
    hits: List<PodcastHit<T>>,
    kind: String,
    open: (T) -> Unit
) {
    if (hits.isEmpty()) return
    item { SectionHeader(stringResource(title)) }
    itemsIndexed(hits, key = { i, hit -> "$kind-$i-${hit.id}" }) { i, hit ->
        ItemRow(
            title = hit.title,
            subtitle = hit.subtitle,
            artworkUrl = hit.coverUrl,
            placeholderKey = hit.title,
            onClick = { open(hit.id) },
            showDivider = i < hits.lastIndex
        )
    }
}
