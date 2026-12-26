// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.player.session

import android.content.Context
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.os.Build
import android.os.Process
import dagger.hilt.android.qualifiers.ApplicationContext
import javax.inject.Inject

/**
 * Which apps, besides those the system trusts, may read the library and change the queue: this
 * app and the Android Auto app. A package name alone proves nothing, so it must also belong to the
 * calling uid and be part of the system or signed by Google.
 */
class ControllerPolicy @Inject constructor(@param:ApplicationContext private val context: Context) {
    /** The app itself: same package and same uid. */
    fun isApp(packageName: String, uid: Int): Boolean =
        packageName == context.packageName && uid == Process.myUid()

    /** The Android Auto app, which shows the library and the player on the car screen. */
    fun isCar(packageName: String, uid: Int): Boolean {
        val packages = context.packageManager
        val info = if (packageName == CAR_PACKAGE) infoOf(packages, packageName) else null
        return info?.uid == uid && (isSystem(info) || isSignedByGoogle(packages, packageName))
    }

    private fun infoOf(packages: PackageManager, packageName: String): ApplicationInfo? = try {
        packages.getApplicationInfo(packageName, 0)
    } catch (ignored: PackageManager.NameNotFoundException) {
        null
    }

    private fun isSystem(info: ApplicationInfo): Boolean = info.flags and SYSTEM_FLAGS != 0

    private fun isSignedByGoogle(packages: PackageManager, packageName: String): Boolean =
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.P &&
            CAR_CERTIFICATES.any {
                packages.hasSigningCertificate(
                    packageName,
                    it.chunked(2) { byte -> byte.toString().toInt(HEX).toByte() }.toByteArray(),
                    PackageManager.CERT_INPUT_SHA256
                )
            }

    companion object {
        const val CAR_PACKAGE = "com.google.android.projection.gearhead"
        private const val HEX = 16
        private const val SYSTEM_FLAGS =
            ApplicationInfo.FLAG_SYSTEM or ApplicationInfo.FLAG_UPDATED_SYSTEM_APP

        /**
         * SHA-256 of the certificates of the Android Auto app, from the host allowlist that the
         * AndroidX Car App Library 1.8.0 ships (`hosts_allowlist_sample`).
         */
        private val CAR_CERTIFICATES = listOf(
            "fdb00c43dbde8b51cb312aa81d3b5fa17713adb94b28f598d77f8eb89daceedf",
            "70811a3eacfd2e83e18da9bfede52df16ce91f2e69a44d21f18ab66991130771",
            "1975b2f17177bc89a5dff31f9e64a6cae281a53dc1d1d59b1d147fe1c82afa00"
        )
    }
}
