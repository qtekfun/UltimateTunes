// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui.navigation

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.SharedTransitionLayout
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.hilt.lifecycle.viewmodel.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavDestination.Companion.hierarchy
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavGraphBuilder
import androidx.navigation.NavHostController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.navigation
import androidx.navigation.compose.rememberNavController
import com.qtekfun.ultimatetunes.R
import com.qtekfun.ultimatetunes.core.player.export.ExportStatus
import com.qtekfun.ultimatetunes.ui.actions.ActionEventEffect
import com.qtekfun.ultimatetunes.ui.actions.CollectionActions
import com.qtekfun.ultimatetunes.ui.actions.ExportFolderPicker
import com.qtekfun.ultimatetunes.ui.actions.ExportReportDialog
import com.qtekfun.ultimatetunes.ui.actions.LibraryActionsViewModel
import com.qtekfun.ultimatetunes.ui.actions.LocalCollectionActions
import com.qtekfun.ultimatetunes.ui.actions.LocalTrackMenu
import com.qtekfun.ultimatetunes.ui.actions.PlaylistPickerSheet
import com.qtekfun.ultimatetunes.ui.actions.TrackMenuActions
import com.qtekfun.ultimatetunes.ui.actions.TrackMenuSheet
import com.qtekfun.ultimatetunes.ui.album.AlbumRoute
import com.qtekfun.ultimatetunes.ui.artist.ArtistRoute
import com.qtekfun.ultimatetunes.ui.charts.ChartsRoute
import com.qtekfun.ultimatetunes.ui.designsystem.LocalAppSnackbar
import com.qtekfun.ultimatetunes.ui.designsystem.LocalAvailability
import com.qtekfun.ultimatetunes.ui.designsystem.LocalOpenSettings
import com.qtekfun.ultimatetunes.ui.designsystem.MessageEffect
import com.qtekfun.ultimatetunes.ui.homescreen.HomeRoute
import com.qtekfun.ultimatetunes.ui.imports.ImportRoute
import com.qtekfun.ultimatetunes.ui.library.DownloadsRoute
import com.qtekfun.ultimatetunes.ui.library.FavouritesRoute
import com.qtekfun.ultimatetunes.ui.library.LibraryRoute
import com.qtekfun.ultimatetunes.ui.lyrics.LyricsHooks
import com.qtekfun.ultimatetunes.ui.lyrics.LyricsViewModel
import com.qtekfun.ultimatetunes.ui.model.TrackTile
import com.qtekfun.ultimatetunes.ui.player.MiniPlayer
import com.qtekfun.ultimatetunes.ui.player.PlayerActions
import com.qtekfun.ultimatetunes.ui.player.PlayerUiState
import com.qtekfun.ultimatetunes.ui.player.PlayerViewModel
import com.qtekfun.ultimatetunes.ui.playlists.PlaylistRoute
import com.qtekfun.ultimatetunes.ui.podcasts.EpisodeRoute
import com.qtekfun.ultimatetunes.ui.podcasts.PodcastShowRoute
import com.qtekfun.ultimatetunes.ui.radio.StationRoute
import com.qtekfun.ultimatetunes.ui.search.SearchRoute
import com.qtekfun.ultimatetunes.ui.settings.SettingsRoute
import com.qtekfun.ultimatetunes.ui.theme.Dimens

/** Over the full player, messages sit below its close button. */
private val FULL_PLAYER_SNACKBAR_TOP = 48.dp

/** Test tag of the app-wide snackbar host. */
const val APP_SNACKBAR_TAG = "app.snackbar"

/**
 * The app once connected: the three tabs with their bar, the mini player above it, and the full
 * player over everything, sliding up from the bottom like a sheet (SPEC §5).
 */
@Composable
fun MainScreen(
    askNotifications: Boolean = false,
    onNotificationsAnswered: () -> Unit = {},
    playerViewModel: PlayerViewModel = hiltViewModel(),
    lyricsViewModel: LyricsViewModel = hiltViewModel(),
    actionsViewModel: LibraryActionsViewModel = hiltViewModel()
) {
    val navController = rememberNavController()
    val player by playerViewModel.state.collectAsStateWithLifecycle()
    val lyrics = lyricsHooks(lyricsViewModel)
    var expanded by rememberSaveable { mutableStateOf(false) }
    val actions = remember(playerViewModel) { PlayerActions.of(playerViewModel) }
    val snackbar = remember { SnackbarHostState() }
    var menuTrack by remember { mutableStateOf<TrackTile?>(null) }
    MessageEffect(player.message, snackbar, playerViewModel::dismissMessage)
    NotificationPermission(askNotifications, onNotificationsAnswered)
    val availability by playerViewModel.availability.collectAsStateWithLifecycle()
    NotOnPhoneEffect(player.notOnPhone, snackbar, playerViewModel::dismissNotOnPhone)

    ProvideLibraryActions(actionsViewModel, onOpenMenu = { menuTrack = it }) {
        CompositionLocalProvider(
            LocalAppSnackbar provides snackbar,
            LocalAvailability provides availability
        ) {
            MainLayout(
                navController = navController,
                player = player,
                actions = actions,
                lyrics = lyrics,
                expanded = expanded,
                onExpandedChange = { expanded = it },
                snackbar = snackbar,
                banner = { ExportBanner(actionsViewModel) },
                onPlay = playerViewModel::play
            )
        }
    }
    LibraryActionsHost(
        viewModel = actionsViewModel,
        snackbar = snackbar,
        menuTrack = menuTrack,
        onMenuDismiss = { menuTrack = null },
        menuActions = trackMenuActions(
            player = playerViewModel,
            actions = actionsViewModel,
            navController = navController,
            collapse = { expanded = false }
        )
    )
}

/**
 * The tabs with the mini player and the bar, and the full player over them when [expanded].
 * The mini player keeps its place while the full player is open, so nothing under the full
 * player moves while it slides.
 */
@Suppress("LongParameterList") // The pieces of the main screen, passed down once.
@Composable
private fun MainLayout(
    navController: NavHostController,
    player: PlayerUiState,
    actions: PlayerActions,
    lyrics: LyricsHooks,
    expanded: Boolean,
    onExpandedChange: (Boolean) -> Unit,
    snackbar: SnackbarHostState,
    banner: @Composable () -> Unit,
    onPlay: (List<TrackTile>, Int) -> Unit
) {
    val hasTrack = player.current != null
    var bottomBarHeight by remember { mutableIntStateOf(0) }
    SharedTransitionLayout {
        Box(Modifier.fillMaxSize()) {
            Scaffold(
                // Under the open full player, TalkBack must not reach the hidden tabs and mini player.
                modifier = if (hasTrack && expanded) Modifier.clearAndSetSemantics {} else Modifier,
                containerColor = MaterialTheme.colorScheme.background,
                contentWindowInsets = WindowInsets(0),
                bottomBar = {
                    Column(Modifier.onSizeChanged { bottomBarHeight = it.height }) {
                        banner()
                        MiniArtworkMotion(expanded) {
                            MiniPlayerBar(
                                visible = hasTrack,
                                player = player,
                                actions = actions,
                                onOpen = { onExpandedChange(true) }
                            )
                        }
                        TabBar(navController)
                    }
                }
            ) { padding ->
                TabsNavHost(
                    navController = navController,
                    contentPadding = PaddingValues(bottom = padding.calculateBottomPadding()),
                    onPlay = onPlay
                )
                // After the NavHost in the same subcomposition, so it is registered after the
                // NavHost's own handler (also on recreation) and wins over the tab's back stack: back
                // closes the full player and shows the screen under it, it does not leave that screen.
                BackHandler(enabled = hasTrack && expanded) { onExpandedChange(false) }
            }
            FullPlayerOverlay(
                visible = hasTrack && expanded,
                player = player,
                actions = actions,
                lyrics = lyrics,
                onCollapse = { onExpandedChange(false) }
            )
            // Over everything, so a message after an action in the full player shows too: there at
            // the top, over the artwork and clear of the controls; otherwise above the mini player and
            // the tab bar.
            val overPlayer = hasTrack && expanded
            SnackbarHost(
                hostState = snackbar,
                modifier = Modifier
                    .align(if (overPlayer) Alignment.TopCenter else Alignment.BottomCenter)
                    .then(
                        if (overPlayer) {
                            Modifier.statusBarsPadding().padding(top = FULL_PLAYER_SNACKBAR_TOP)
                        } else {
                            Modifier.padding(
                                bottom = with(LocalDensity.current) { bottomBarHeight.toDp() }
                            )
                        }
                    )
                    .testTag(APP_SNACKBAR_TAG)
            )
        }
    }
}

/** The mini player above the tab bar. */
@Composable
private fun MiniPlayerBar(
    visible: Boolean,
    player: PlayerUiState,
    actions: PlayerActions,
    onOpen: () -> Unit
) {
    AnimatedVisibility(
        visible = visible,
        enter = fadeIn() + expandVertically(),
        exit = fadeOut() + shrinkVertically()
    ) {
        MiniPlayer(state = player, actions = actions, onOpen = onOpen)
    }
}

@Composable
private fun TabBar(navController: NavHostController) {
    val backStackEntry by navController.currentBackStackEntryAsState()
    val destination = backStackEntry?.destination
    NavigationBar(containerColor = MaterialTheme.colorScheme.surfaceContainer) {
        Tab.entries.forEach { tab ->
            val selected = destination?.hierarchy?.any { it.route == tab.route } == true
            NavigationBarItem(
                selected = selected,
                onClick = {
                    if (selected) {
                        // Tapping the open tab again goes back to its first screen.
                        navController.popBackStack(tab.home, inclusive = false)
                    } else {
                        navController.navigate(tab.route) {
                            popUpTo(navController.graph.findStartDestination().id) {
                                saveState = true
                            }
                            launchSingleTop = true
                            restoreState = true
                        }
                    }
                },
                icon = { Icon(painterResource(tab.icon), contentDescription = null) },
                label = { Text(stringResource(tab.label), maxLines = 1) },
                colors = NavigationBarItemDefaults.colors(
                    selectedIconColor = MaterialTheme.colorScheme.primary,
                    selectedTextColor = MaterialTheme.colorScheme.primary,
                    indicatorColor = Color.Transparent,
                    unselectedIconColor = MaterialTheme.colorScheme.onSurfaceVariant,
                    unselectedTextColor = MaterialTheme.colorScheme.onSurfaceVariant
                ),
                modifier = Modifier.testTag(tab.testTag)
            )
        }
    }
}

@Composable
private fun TabsNavHost(
    navController: NavHostController,
    contentPadding: PaddingValues,
    onPlay: (List<TrackTile>, Int) -> Unit
) {
    NavHost(
        navController = navController,
        startDestination = Tab.HOME.route,
        enterTransition = { screenEnter() },
        exitTransition = { screenExit() },
        popEnterTransition = { screenPopEnter() },
        popExitTransition = { screenPopExit() }
    ) {
        Tab.entries.forEach { tab ->
            navigation(route = tab.route, startDestination = tab.home) {
                composable(tab.home) {
                    val navigator = rememberNavigator(tab, navController, onPlay)
                    WithSettings(navigator) { TabHome(tab, contentPadding, navigator) }
                }
                details(tab, navController, contentPadding, onPlay)
                pages(tab, navController, contentPadding, onPlay)
            }
        }
    }
}

/** Gives a screen's header its Settings button, opening in the screen's own tab. */
@Composable
private fun WithSettings(navigator: Navigator, content: @Composable () -> Unit) {
    val open: () -> Unit = remember(navigator) { { navigator.openPage(LibraryPage.SETTINGS) } }
    CompositionLocalProvider(LocalOpenSettings provides open, content = content)
}

/** The first screen of [tab]. */
@Composable
private fun TabHome(tab: Tab, contentPadding: PaddingValues, navigator: Navigator) {
    when (tab) {
        Tab.HOME -> HomeRoute(contentPadding, navigator)
        Tab.LIBRARY -> LibraryRoute(contentPadding, navigator)
        Tab.SEARCH -> SearchRoute(contentPadding, navigator)
    }
}

/** Where screens inside [tab] go: always inside the same tab. */
@Composable
private fun rememberNavigator(
    tab: Tab,
    navController: NavHostController,
    onPlay: (List<TrackTile>, Int) -> Unit
): Navigator = remember(tab, navController, onPlay) {
    Navigator(
        back = { navController.popBackStack() },
        play = onPlay,
        openAlbum = { navController.navigate(tab.album(it)) },
        openArtist = { navController.navigate(tab.artist(it)) },
        openPlaylist = { navController.navigate(tab.playlist(it)) },
        openShow = { navController.navigate(tab.podcastShow(it)) },
        openEpisode = { navController.navigate(tab.episode(it)) },
        openStation = { navController.navigate(tab.station(it)) },
        openCharts = { navController.navigate(tab.charts) },
        openPage = { navController.navigate(tab.page(it)) { launchSingleTop = true } }
    )
}

/** Stations, albums, artists and playlists, inside [tab]. */
private fun NavGraphBuilder.details(
    tab: Tab,
    navController: NavHostController,
    contentPadding: PaddingValues,
    onPlay: (List<TrackTile>, Int) -> Unit
) {
    composable(tab.stationPattern) {
        WithSettings(rememberNavigator(tab, navController, onPlay)) {
            StationRoute(
                contentPadding = contentPadding,
                onBack = { navController.popBackStack() },
                onPlay = onPlay
            )
        }
    }
    composable(tab.chartsPattern) {
        WithSettings(rememberNavigator(tab, navController, onPlay)) {
            ChartsRoute(
                contentPadding = contentPadding,
                onBack = { navController.popBackStack() },
                onPlay = onPlay
            )
        }
    }
    composable(tab.albumPattern) {
        val navigator = rememberNavigator(tab, navController, onPlay)
        WithSettings(navigator) { AlbumRoute(contentPadding, navigator) }
    }
    composable(tab.artistPattern) {
        val navigator = rememberNavigator(tab, navController, onPlay)
        WithSettings(navigator) { ArtistRoute(contentPadding, navigator) }
    }
    composable(tab.showPattern) {
        val navigator = rememberNavigator(tab, navController, onPlay)
        WithSettings(navigator) { PodcastShowRoute(contentPadding, navigator) }
    }
    composable(tab.episodePattern) {
        val navigator = rememberNavigator(tab, navController, onPlay)
        WithSettings(navigator) { EpisodeRoute(contentPadding, navigator) }
    }
    composable(tab.playlistPattern) {
        val navigator = rememberNavigator(tab, navController, onPlay)
        WithSettings(navigator) { PlaylistRoute(contentPadding, navigator) }
    }
}

/** Favourites, Downloads, Import and Settings, inside [tab]. */
private fun NavGraphBuilder.pages(
    tab: Tab,
    navController: NavHostController,
    contentPadding: PaddingValues,
    onPlay: (List<TrackTile>, Int) -> Unit
) {
    LibraryPage.entries.forEach { page ->
        composable(tab.page(page)) {
            val navigator = rememberNavigator(tab, navController, onPlay)
            WithSettings(navigator) {
                when (page) {
                    LibraryPage.FAVOURITES -> FavouritesRoute(contentPadding, navigator)
                    LibraryPage.DOWNLOADS -> DownloadsRoute(contentPadding, navigator)
                    LibraryPage.IMPORT -> ImportRoute(contentPadding, navigator)
                    LibraryPage.SETTINGS -> SettingsRoute(contentPadding, navigator)
                }
            }
        }
    }
}
