package com.frhfeng.svsutil;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;

import java.io.File;
import java.io.FileInputStream;
import java.io.OutputStream;

/**
 * Publishes an app-private file into the shared Movies / Pictures collection via MediaStore,
 * so Gallery apps and file managers can find it. Returns the public relative path or throws.
 */
public class GalleryExporter {
    public static String export(Context ctx, String srcPath, boolean isVideo) {
        File src = new File(srcPath);
        if (!src.isFile()) {
            throw new RuntimeException("源文件不存在");
        }
        ContentResolver cr = ctx.getContentResolver();
        String name = src.getName();
        String mime = isVideo ? "video/mp4" : "image/jpeg";
        String dir = isVideo ? Environment.DIRECTORY_MOVIES : Environment.DIRECTORY_PICTURES;
        String rel = dir + "/SportsVlogStudio";
        Uri col = isVideo ? MediaStore.Video.Media.EXTERNAL_CONTENT_URI
                : MediaStore.Images.Media.EXTERNAL_CONTENT_URI;

        ContentValues v = new ContentValues();
        v.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
        v.put(MediaStore.MediaColumns.MIME_TYPE, mime);
        boolean pending = false;
        if (Build.VERSION.SDK_INT >= 29) {
            v.put(MediaStore.MediaColumns.RELATIVE_PATH, rel);
            v.put(MediaStore.MediaColumns.IS_PENDING, 1);
            pending = true;
        }
        Uri uri = null;
        try {
            uri = cr.insert(col, v);
            if (uri == null) {
                throw new RuntimeException("MediaStore.insert 返回空");
            }
            OutputStream out = cr.openOutputStream(uri);
            if (out == null) {
                throw new RuntimeException("无法打开相册输出流");
            }
            try {
                FileInputStream in = new FileInputStream(src);
                try {
                    byte[] buf = new byte[1024 * 1024];
                    int n;
                    while ((n = in.read(buf)) > 0) {
                        out.write(buf, 0, n);
                    }
                    out.flush();
                } finally {
                    try { in.close(); } catch (Exception ignored) {}
                }
            } finally {
                try { out.close(); } catch (Exception ignored) {}
            }
            if (pending) {
                ContentValues done = new ContentValues();
                done.put(MediaStore.MediaColumns.IS_PENDING, 0);
                cr.update(uri, done, null, null);
            }
            return rel + "/" + name;
        } catch (Exception e) {
            if (uri != null) {
                try { cr.delete(uri, null, null); } catch (Exception ignored) {}
            }
            String msg = e.getMessage();
            throw new RuntimeException(msg == null ? e.toString() : msg);
        }
    }
}
