// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.player.session

import android.content.Context
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.os.Process
import io.mockk.every
import io.mockk.mockk
import io.mockk.mockkStatic
import io.mockk.unmockkAll
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

private const val CAR_UID = 10_200

class ControllerPolicyTest {
    private val packages = mockk<PackageManager>()
    private val policy = ControllerPolicy(
        mockk<Context> {
            every { packageName } returns "com.example.app"
            every { packageManager } returns packages
        }
    )

    @AfterEach
    fun unmock() = unmockkAll()

    @Test
    fun `the app is itself only with its own uid`() {
        mockkStatic(Process::class)
        every { Process.myUid() } returns 10_100
        assertTrue(policy.isApp("com.example.app", 10_100))
        assertFalse(policy.isApp("com.example.app", 10_101))
        assertFalse(policy.isApp("org.example.other", 10_100))
    }

    @Test
    fun `the Android Auto of the system is the car`() {
        installed(ApplicationInfo.FLAG_SYSTEM)
        assertTrue(policy.isCar(ControllerPolicy.CAR_PACKAGE, CAR_UID))
        installed(ApplicationInfo.FLAG_UPDATED_SYSTEM_APP)
        assertTrue(policy.isCar(ControllerPolicy.CAR_PACKAGE, CAR_UID))
    }

    @Test
    fun `a borrowed name is not the car`() {
        // Another uid says it is Android Auto; another app; an app with that name of its own.
        installed(ApplicationInfo.FLAG_SYSTEM)
        assertFalse(policy.isCar(ControllerPolicy.CAR_PACKAGE, CAR_UID + 1))
        assertFalse(policy.isCar("org.example.other", CAR_UID))
        installed(0)
        assertFalse(policy.isCar(ControllerPolicy.CAR_PACKAGE, CAR_UID))
    }

    @Test
    fun `without Android Auto nobody is the car`() {
        every { packages.getApplicationInfo(any<String>(), any<Int>()) } throws
            PackageManager.NameNotFoundException()
        assertFalse(policy.isCar(ControllerPolicy.CAR_PACKAGE, CAR_UID))
    }

    private fun installed(flags: Int) {
        val info = ApplicationInfo().also {
            it.uid = CAR_UID
            it.flags = flags
        }
        every { packages.getApplicationInfo(any<String>(), any<Int>()) } returns info
    }
}
