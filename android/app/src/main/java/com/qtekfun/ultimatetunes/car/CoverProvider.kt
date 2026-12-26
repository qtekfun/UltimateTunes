// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.car

import android.content.ContentProvider
import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.net.Uri
import android.os.Binder
import android.os.ParcelFileDescriptor
import com.qtekfun.ultimatetunes.availability.OfflineCovers
import com.qtekfun.ultimatetunes.availability.fetchCover
import com.qtekfun.ultimatetunes.core.api.TunesApi
import com.qtekfun.ultimatetunes.core.api.di.TunesHttpClient
import com.qtekfun.ultimatetunes.core.player.session.ControllerPolicy
import dagger.hilt.EntryPoint
import dagger.hilt.InstallIn
import dagger.hilt.android.EntryPointAccessors
import dagger.hilt.components.SingletonComponent
import java.io.File
import java.io.FileNotFoundException
import okhttp3.OkHttpClient

/**
 * Hands the covers of the library to the Android Auto app, which reads pictures only from
 * addresses on the phone. Read only, for that app and this one ([ControllerPolicy]); the address
 * has the id of the cover and nothing else.
 */
class CoverProvider : ContentProvider() {
    @EntryPoint
    @InstallIn(SingletonComponent::class)
    interface Dependencies {
        fun policy(): ControllerPolicy
        fun kept(): OfflineCovers
        fun api(): TunesApi

        @TunesHttpClient
        fun client(): OkHttpClient
    }

    private val dependencies by lazy {
        EntryPointAccessors.fromApplication(application(), Dependencies::class.java)
    }

    private val covers by lazy {
        CarCovers(dependencies.kept(), File(application().cacheDir, "car-covers")) {
            fetchCover(it, SIZE_PX, dependencies.api(), dependencies.client())
        }
    }

    private fun application(): Context = checkNotNull(context).applicationContext

    override fun onCreate(): Boolean = true

    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor {
        val caller = callingPackage.orEmpty()
        val uid = Binder.getCallingUid()
        if (!dependencies.policy().run { isCar(caller, uid) || isApp(caller, uid) }) {
            throw SecurityException("Not allowed")
        }
        val file = uri.pathSegments.singleOrNull()?.takeIf { mode == "r" }?.let(covers::file)
            ?: throw FileNotFoundException("No such cover")
        return ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
    }

    override fun getType(uri: Uri): String = "image/*"

    override fun query(
        uri: Uri,
        projection: Array<out String>?,
        selection: String?,
        selectionArgs: Array<out String>?,
        sortOrder: String?
    ): Cursor? = null

    override fun insert(uri: Uri, values: ContentValues?): Uri? = null

    override fun update(
        uri: Uri,
        values: ContentValues?,
        selection: String?,
        selectionArgs: Array<out String>?
    ): Int = 0

    override fun delete(uri: Uri, selection: String?, selectionArgs: Array<out String>?): Int = 0

    private companion object {
        /** Enough for a cover in a grid of the car screen. */
        const val SIZE_PX = 320
    }
}
