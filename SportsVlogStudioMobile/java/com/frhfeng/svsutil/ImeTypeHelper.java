package com.frhfeng.svsutil;

import android.app.Activity;
import android.content.Context;
import android.text.InputType;
import android.view.View;
import android.view.inputmethod.InputMethodManager;

import java.lang.reflect.Field;

/**
 * Switches the SDL2 Android IME between normal text and secure password keyboard.
 * p4a's SDLActivity exposes "public static int keyboardInputType" and uses it in
 * onCreateInputConnection(); we update it and restart input on the SDL surface so the
 * currently shown keyboard switches immediately (no separate dialog needed).
 */
public class ImeTypeHelper {
    private static void apply(Activity act, boolean on) {
        try {
            Class<?> sdl = Class.forName("org.libsdl.app.SDLActivity");
            int type = on
                    ? (InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD)
                    : (InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
            try {
                Field f = sdl.getField("keyboardInputType");
                f.setInt(null, type);
            } catch (Throwable t) {
                try {
                    Field f = sdl.getDeclaredField("keyboardInputType");
                    f.setAccessible(true);
                    f.setInt(null, type);
                } catch (Throwable ignored) {
                }
            }
            View v = null;
            try {
                Field sf = sdl.getDeclaredField("mSurface");
                sf.setAccessible(true);
                Object o = sf.get(null);
                if (o instanceof View) {
                    v = (View) o;
                }
            } catch (Throwable ignored) {
            }
            if (v == null) {
                try {
                    v = act.getWindow().getCurrentFocus();
                } catch (Throwable ignored) {
                }
            }
            if (v == null) {
                try {
                    v = act.getWindow().getDecorView();
                } catch (Throwable ignored) {
                }
            }
            if (v != null) {
                InputMethodManager imm = (InputMethodManager) act.getSystemService(Context.INPUT_METHOD_SERVICE);
                if (imm != null) {
                    imm.restartInput(v);
                }
            }
        } catch (Throwable ignored) {
        }
    }

    public static void setPasswordMode(final Activity act, final boolean on) {
        if (act == null) {
            return;
        }
        act.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                apply(act, on);
            }
        });
    }
}
