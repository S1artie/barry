// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import de.firehead.barry.Scanner
import de.firehead.barry.input.ScanOptions
import de.firehead.barry.input.symbologies.Code39Options

class FirstKotlin : Activity() {
    private lateinit var picker: Picker

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        picker = Picker(this)
    }

    override fun onActivityResult(request: Int, status: Int, data: Intent?) {
        super.onActivityResult(request, status, data)
        picker.selected(request, status, data)
    }

    override fun onDestroy() {
        picker.destroy()
        super.onDestroy()
    }
}

/** One owner per selected batch. Picker opens, uses and closes it on a single worker. */
internal class Scan : AutoCloseable {
    private val scanner = Scanner()

    fun frame(gray: ByteArray, width: Int, height: Int, budgetMs: Long, code39: Boolean): String {
        val options = ScanOptions.builder().budgetMs(budgetMs)
        if (code39) options.symbologies(Code39Options.defaults())
        val result = scanner.scanGray(gray, width, height, width, options.build())
        return ScanReport.describeFrame(result)
    }

    override fun close() = scanner.close()

    companion object {
        @JvmStatic fun run(gray: ByteArray): String {
            val result = Scanner().use { it.scanGray(gray, 405, 100, 405) }
            val verdict = if (ScanReport.matchesFixture(result)) "matched" else "mismatch"
            return "${ScanReport.describe(result)}\nFixture $verdict"
        }
    }
}
