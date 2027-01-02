package com.frhfeng.svsutil;

import android.app.AlertDialog;
import android.content.Context;
import android.content.DialogInterface;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.WindowManager;
import android.widget.EditText;

/**
 * Native Android password dialog. Avoids pyjnius overload/proxy pitfalls on the Python side:
 * Python calls show(), then polls isShowing() / wasConfirmed() / getResult().
 */
public class PasswordDialog {
    private static AlertDialog dialog;
    private static EditText input;
    private static volatile String result = "";
    private static volatile boolean confirmed = false;
    private static volatile String lastError = "";

    public static void show(final Context ctx, final String title) {
        result = "";
        confirmed = false;
        lastError = "";
        Runnable r = new Runnable() {
            @Override
            public void run() {
                try {
                    if (dialog != null && dialog.isShowing()) {
                        try { dialog.dismiss(); } catch (Exception ignored) {}
                    }
                    EditText et = new EditText(ctx);
                    et.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
                    et.setSingleLine(true);
                    et.setHint("Garmin 密码");
                    input = et;
                    AlertDialog.Builder b = new AlertDialog.Builder(ctx);
                    b.setTitle(title);
                    b.setView(et);
                    b.setPositiveButton("确定", new DialogInterface.OnClickListener() {
                        @Override
                        public void onClick(DialogInterface d, int which) {
                            try {
                                result = input.getText().toString();
                                confirmed = true;
                            } catch (Exception e) {
                                result = "";
                                confirmed = false;
                            }
                        }
                    });
                    b.setNegativeButton("取消", new DialogInterface.OnClickListener() {
                        @Override
                        public void onClick(DialogInterface d, int which) {
                            confirmed = false;
                        }
                    });
                    dialog = b.create();
                    dialog.show();
                    try {
                        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE);
                        if (input != null) {
                            input.requestFocus();
                        }
                    } catch (Exception ignored) {}
                } catch (Throwable t) {
                    lastError = String.valueOf(t.getMessage());
                    dialog = null;
                }
            }
        };
        if (Looper.myLooper() == Looper.getMainLooper()) {
            r.run();
        } else {
            new Handler(Looper.getMainLooper()).post(r);
        }
    }

    public static boolean isShowing() {
        try {
            return dialog != null && dialog.isShowing();
        } catch (Throwable t) {
            return false;
        }
    }

    public static String getResult() {
        return result == null ? "" : result;
    }

    public static boolean wasConfirmed() {
        return confirmed;
    }

    public static String getLastError() {
        return lastError == null ? "" : lastError;
    }
}
