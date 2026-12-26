package financetracker.ondevice;

import android.app.PendingIntent;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.ClipData;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.provider.DocumentsContract;
import android.webkit.WebView;
import android.widget.Toast;

import androidx.core.content.FileProvider;
import androidx.webkit.JavaScriptReplyProxy;
import androidx.webkit.WebMessageCompat;
import androidx.webkit.WebViewCompat;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;

/** What the page can ask to the phone, and nothing else. The other side, and how they talk, is in res/raw/platform.js. */
final class Bridge implements WebViewCompat.WebMessageListener {
    static final int SAVE = 2, SHARE = 3;

    /** The request that waits for the person to choose. */
    private record Asked(int id, JavaScriptReplyProxy page) {
        void answer(boolean value) {
            page.postMessage("{\"id\":" + id + ",\"answer\":" + value + "}");
        }

        void wrong(String text) {
            page.postMessage("{\"id\":" + id + ",\"error\":" + JSONObject.quote(text) + "}");
        }
    }

    private final MainActivity app;
    private final Inbox inbox;
    private final File saving;                     // on disk: the phone can close the app while the person chooses where
    private JSONObject withBytes;                  // the request whose bytes come in the next message
    private Asked choosing;
    private List<File> given = new ArrayList<>();

    Bridge(MainActivity app, Inbox inbox) {
        this.app = app;
        this.inbox = inbox;
        saving = new File(app.getCacheDir(), "saving");
    }

    @Override
    public void onPostMessage(WebView view, WebMessageCompat message, Uri from, boolean isMainFrame, JavaScriptReplyProxy page) {
        if (!isMainFrame || !Site.isMine(from)) return;
        try {
            if (message.getType() == WebMessageCompat.TYPE_ARRAY_BUFFER) {
                JSONObject request = withBytes;
                withBytes = null;
                if (request != null) give(request, message.getArrayBuffer(), new Asked(request.getInt("id"), page));
                return;
            }
            JSONObject request = new JSONObject(message.getData());
            Asked asked = new Asked(request.getInt("id"), page);
            switch (request.getString("what")) {
                case "save", "share" -> withBytes = request;
                case "received" -> app.inOrder(() -> handOver(asked));
                case "done" -> app.inOrder(() -> {
                    inbox.forget(given);
                    app.runOnUiThread(() -> asked.answer(true));
                });
                case "colour" -> app.paint(Color.parseColor(request.getString("colour")));
                case "open" -> app.reportFullyDrawn();             // for the measures: the page is on the screen, with its data
                default -> throw new JSONException("unknown");
            }
        } catch (JSONException | IllegalArgumentException e) { /* the page of this same app does not send this */ }
    }

    // ---------------------------------------------------------------- what was shared with the app
    private void handOver(Asked asked) {
        List<byte[]> contents = new ArrayList<>();
        JSONArray about = new JSONArray();
        given = inbox.waiting();
        try {
            for (File file : given) {
                contents.add(Files.readAllBytes(file.toPath()));
                about.put(new JSONObject().put("name", Inbox.nameOf(file)));
            }
            if (inbox.failed() && contents.isEmpty()) throw new IOException("not read");
            String answer = new JSONObject().put("id", asked.id()).put("files", about).put("text", "").toString();
            app.runOnUiThread(() -> {
                asked.page().postMessage(answer);
                contents.forEach(asked.page()::postMessage);
            });
        } catch (IOException | JSONException e) {
            app.runOnUiThread(() -> asked.wrong("It could not be read"));
        }
    }

    // ---------------------------------------------------------------- saving and sharing
    private void give(JSONObject request, byte[] bytes, Asked asked) throws JSONException {
        boolean isShare = "share".equals(request.getString("what"));
        String name = request.getString("name").replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", "_"), type = request.optString("type").isEmpty() ? "application/octet-stream" : request.getString("type");
        if (choosing != null) choosing.answer(false);
        choosing = asked;
        app.inOrder(() -> {
            try {
                File shared = new File(app.getCacheDir(), "share");
                forget(shared);
                File file = isShare ? new File(shared, name) : saving;
                Files.createDirectories(file.getParentFile().toPath());
                Files.write(file.toPath(), bytes);
                app.runOnUiThread(() -> {
                    if (isShare) share(file, name, type); else askWhere(name, type);
                });
            } catch (IOException e) {
                app.runOnUiThread(() -> finish(null, false));
            }
        });
    }

    private static void forget(File folder) {
        File[] old = folder.listFiles();
        if (old != null) for (File file : old) file.delete();
    }

    private void askWhere(String name, String type) {
        try {
            app.startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(type).putExtra(Intent.EXTRA_TITLE, name), SAVE);
        } catch (ActivityNotFoundException e) {
            finish(null, false);
        }
    }

    /** Where the person wants the file, or null if they changed their mind. */
    void onWhere(Uri where) {
        app.inOrder(() -> {
            Boolean done = false;
            if (where != null) {
                try (OutputStream out = app.getContentResolver().openOutputStream(where)) {
                    if (out == null) throw new IOException("closed");
                    Files.copy(saving.toPath(), out);
                    done = true;
                } catch (IOException | RuntimeException e) {
                    done = null;
                }
                if (done == null) {
                    try {
                        DocumentsContract.deleteDocument(app.getContentResolver(), where);      // it would look like a good copy
                    } catch (IOException | RuntimeException e) { /* it cannot be deleted from here */ }
                }
            }
            saving.delete();
            Boolean said = done;
            app.runOnUiThread(() -> finish(said, where != null));
        });
    }

    /** `done`: null if it went wrong. The page may not be the one that asked, if the phone closed the app: then the phone says it. */
    private void finish(Boolean done, boolean chosen) {
        Asked asked = choosing;
        choosing = null;
        if (asked == null) {
            if (chosen) Toast.makeText(app, done == null ? R.string.not_saved : R.string.saved, Toast.LENGTH_LONG).show();
        } else if (done == null) {
            asked.wrong(app.getString(R.string.not_saved));
        } else {
            asked.answer(done);
        }
    }

    private void share(File file, String name, String type) {
        Uri handed = FileProvider.getUriForFile(app, app.getPackageName() + ".files", file);
        Intent send = new Intent(Intent.ACTION_SEND).setType(type).putExtra(Intent.EXTRA_STREAM, handed).putExtra(Intent.EXTRA_SUBJECT, name).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        send.setClipData(ClipData.newRawUri(name, handed));
        Chosen.app = false;
        PendingIntent chosen = PendingIntent.getBroadcast(app, 0, new Intent(app, Chosen.class), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Intent menu = Intent.createChooser(send, null, chosen.getIntentSender())
                .putExtra(Intent.EXTRA_EXCLUDE_COMPONENTS, new ComponentName[] {new ComponentName(app, MainActivity.class)});
        app.startActivityForResult(menu, SHARE);
    }

    /** The menu of the phone was closed. A copy only counts as made if an app was chosen: that is said apart, and maybe a bit later. */
    void onShared() {
        new Handler(Looper.getMainLooper()).postDelayed(() -> finish(Chosen.app, false), 700);
    }

    public static final class Chosen extends BroadcastReceiver {
        private static boolean app;

        @Override
        public void onReceive(Context context, Intent intent) {
            app = true;
        }
    }
}
