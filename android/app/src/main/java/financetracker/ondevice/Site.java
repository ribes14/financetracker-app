package financetracker.ondevice;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import androidx.webkit.WebViewAssetLoader;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.Map;

/** The site that goes inside the app, and what its pages can open. */
final class Site {
    /**
     * Where the pages believe they are. It is not on the internet: Google keeps this name so that apps can use it for their own files.
     * NEVER change it: the browser of the phone keeps the data of each address apart, and with another one the app would be empty.
     */
    static final String ORIGIN = "https://" + WebViewAssetLoader.DEFAULT_DOMAIN;
    static final String APP = "/app/";

    private static final Map<String, String> TYPES = Map.ofEntries(
            Map.entry("html", "text/html"), Map.entry("css", "text/css"), Map.entry("js", "text/javascript"), Map.entry("mjs", "text/javascript"),
            Map.entry("json", "application/json"), Map.entry("webmanifest", "application/manifest+json"), Map.entry("txt", "text/plain"),
            Map.entry("wasm", "application/wasm"), Map.entry("svg", "image/svg+xml"), Map.entry("png", "image/png"),
            Map.entry("webp", "image/webp"), Map.entry("woff2", "font/woff2"));

    private Site() {}

    static boolean isMine(Uri url) {
        return "https".equals(url.getScheme()) && WebViewAssetLoader.DEFAULT_DOMAIN.equals(url.getAuthority());
    }

    /** What a page gets for any address that is not a file of the site. */
    static WebResourceResponse nothing() {
        return new WebResourceResponse("text/plain", "utf-8", 404, "Not found", Collections.emptyMap(), new ByteArrayInputStream(new byte[0]));
    }

    private static WebResourceResponse file(Context context, String path) {
        String name = path.isEmpty() || path.endsWith("/") ? path + "index.html" : path;
        String type = TYPES.getOrDefault(name.substring(name.lastIndexOf('.') + 1), "application/octet-stream");
        boolean isText = type.startsWith("text/") || type.contains("json");
        try {
            return new WebResourceResponse(type, isText ? "utf-8" : null, 200, "OK", Map.of("X-Content-Type-Options", "nosniff"), context.getAssets().open(name));
        } catch (IOException e) {
            return nothing();
        }
    }

    static byte[] read(InputStream in) throws IOException {
        try (in) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] part = new byte[65536];
            for (int n; (n = in.read(part)) != -1; ) out.write(part, 0, n);
            return out.toByteArray();
        }
    }

    /** Only the pages of the project, that version.json names: an address could be used to carry something out. */
    private static boolean isOfTheProject(Context context, Uri url) {
        if (!"https".equals(url.getScheme()) || url.getQuery() != null || url.getFragment() != null) return false;
        try {
            JSONObject about = new JSONObject(new String(read(context.getAssets().open("version.json")), StandardCharsets.UTF_8));
            for (String key : new String[] {"source", "url"}) {
                String start = about.optString(key).replaceAll("/+$", "");
                if (!start.isEmpty() && (url.toString().equals(start) || url.toString().startsWith(start + "/"))) return true;
            }
        } catch (IOException | JSONException e) { /* then it is of nobody */ }
        return false;
    }

    /** Outside there is no internet for this app: the browser opens it, if the person says yes. */
    private static void ask(Activity activity, Uri url) {
        new AlertDialog.Builder(activity)
                .setTitle(R.string.open_link)
                .setMessage(activity.getString(R.string.open_link_text, url))
                .setNegativeButton(R.string.cancel, null)
                .setPositiveButton(R.string.open, (dialog, button) -> {
                    try {
                        activity.startActivity(new Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE));
                    } catch (ActivityNotFoundException e) {
                        Toast.makeText(activity, R.string.no_browser, Toast.LENGTH_LONG).show();
                    }
                })
                .show();
    }

    /** Answers every request with the files of the site, and lets no page go anywhere else. */
    abstract static class Client extends WebViewClient {
        private final Activity activity;
        private final WebViewAssetLoader files;

        Client(Activity activity) {
            this.activity = activity;
            files = new WebViewAssetLoader.Builder().addPathHandler("/", path -> file(activity, path)).build();
        }

        /** True if this window is not the one for that page, and it was opened in the other one. */
        abstract boolean goesToTheOther(Uri page);

        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
            WebResourceResponse found = files.shouldInterceptRequest(request.getUrl());
            return found != null ? found : nothing();
        }

        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri url = request.getUrl();
            if (isMine(url)) return request.isForMainFrame() && goesToTheOther(url);
            if (request.isForMainFrame() && isOfTheProject(activity, url)) ask(activity, url);
            return true;
        }
    }
}
