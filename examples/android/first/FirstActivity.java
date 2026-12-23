// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;

/** Checks the bundled image, then accepts local documents without broad storage permission. */
public final class FirstActivity extends Activity {
    private Picker picker;

    /** {@inheritDoc} */
    @Override protected void onCreate(final Bundle state) {
        super.onCreate(state);
        picker = new Picker(this);
    }

    /** {@inheritDoc} */
    @Override protected void onActivityResult(final int request, final int status, final Intent data) {
        super.onActivityResult(request, status, data);
        picker.selected(request, status, data);
    }

    /** {@inheritDoc} */
    @Override protected void onDestroy() {
        picker.destroy();
        super.onDestroy();
    }
}
