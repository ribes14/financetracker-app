package financetracker.ondevice;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.Gravity;
import android.webkit.JsResult;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ServiceWorkerClient;
import android.webkit.ServiceWorkerController;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.window.OnBackInvokedDispatcher;

import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;

import org.json.JSONObject;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** The app: one window with the page of the site that has everything, and what that page cannot do by itself. */
public final class MainActivity extends Activity {
    private static final int CHOOSE = 1, OLDEST_WEBVIEW = 112;                     // the version of 2023 that Python for the browser needs
    private static final String START = "#current-month", REVIEW = "?staged=1#upload";
    /** A window of the page is closed first, as a browser does. The rest of what is open are steps of its history. */
    private static final String CLOSE_WINDOW = "(() => { const d = [...document.querySelectorAll('dialog[open]')].pop(); if (d) d.close(); return Boolean(d); })()";

    private final ExecutorService work = Executors.newSingleThreadExecutor();
    private final List<Long> stops = new ArrayList<>();
    private FrameLayout all;
    private WebView web;                           // null if it could not be made, or the phone closed it
    private Inbox inbox;
    private Bridge bridge;
    private ValueCallback<Uri[]> choosing;
    private boolean isSeen, isNew;                 // isNew: a page that starts, with no way back to the one before

    @Override
    protected void onCreate(Bundle before) {
        super.onCreate(before);
        all = new FrameLayout(this);
        setContentView(all);
        Screen.fit(this, all);
        Screen.colour(this, all, getColor(R.color.brand));
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) getOnBackInvokedDispatcher().registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::goBack);
        inbox = new Inbox(this);
        bridge = new Bridge(this, inbox);
        if (before != null || !takeShared(getIntent())) open(START);               // with `before`, it was taken already
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        takeShared(intent);
    }

    /** Statements from another app. The page asks for them when it starts, so it starts again. */
    private boolean takeShared(Intent intent) {
        if (!Inbox.isShared(intent)) return false;
        setIntent(new Intent(Intent.ACTION_MAIN));                                 // not once more if the phone closes the app and opens it
        inOrder(() -> {
            inbox.take(intent);
            runOnUiThread(() -> open(REVIEW));
        });
        return true;
    }

    /** Files are read and written outside the thread of the screen, one after another. */
    void inOrder(Runnable job) {
        work.execute(job);
    }

    // ---------------------------------------------------------------- the page
    private void open(String at) {
        if (isDestroyed()) return;
        if (web == null) web = make();
        if (web == null) return;
        isNew = true;
        paint(getColor(R.color.brand));
        web.loadUrl(Site.ORIGIN + Site.APP + at);
    }

    void paint(int colour) {
        Screen.colour(this, all, colour);
    }

    private WebView make() {
        all.removeAllViews();
        WebView made;
        String script;
        try {
            made = new WebView(this);              // it fails if the phone has none
            if (isOld()) throw new UnsupportedOperationException();
            script = "window.androidVersion = " + JSONObject.quote(version(this)) + ";\n" + new String(Site.read(getResources().openRawResource(R.raw.platform)), StandardCharsets.UTF_8);
        } catch (RuntimeException | IOException e) {
            tell(R.string.old_webview);
            return null;
        }
        WebView.setWebContentsDebuggingEnabled(false);
        WebSettings how = made.getSettings();
        how.setJavaScriptEnabled(true);
        how.setDomStorageEnabled(true);
        how.setAllowFileAccess(false);
        how.setAllowContentAccess(false);
        how.setGeolocationEnabled(false);
        how.setSafeBrowsingEnabled(false);
        how.setBuiltInZoomControls(true);          // with two fingers, as in a browser
        how.setDisplayZoomControls(false);
        made.setBackgroundColor(Color.TRANSPARENT);
        Set<String> here = Collections.singleton(Site.ORIGIN);
        WebViewCompat.addWebMessageListener(made, "androidApp", here, bridge);
        WebViewCompat.addDocumentStartJavaScript(made, script, here);
        made.setWebViewClient(new Page());
        made.setWebChromeClient(new Windows());
        ServiceWorkerController.getInstance().setServiceWorkerClient(new ServiceWorkerClient() {      // there is none, and there will not be
            @Override
            public WebResourceResponse shouldInterceptRequest(WebResourceRequest request) {
                return Site.nothing();
            }
        });
        all.addView(made);
        return made;
    }

    private boolean isOld() {
        PackageInfo in = WebViewCompat.getCurrentWebViewPackage(this);
        String version = in == null || in.versionName == null ? "" : in.versionName.split("\\.")[0];
        return (version.matches("\\d{1,6}") && Integer.parseInt(version) < OLDEST_WEBVIEW) || !WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)
                || !WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER) || !WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_ARRAY_BUFFER);
    }

    static String version(Activity activity) {
        try {
            return activity.getPackageManager().getPackageInfo(activity.getPackageName(), 0).versionName;
        } catch (PackageManager.NameNotFoundException e) {
            throw new IllegalStateException(e);
        }
    }

    /** Instead of the page, when there cannot be one. */
    private void tell(int text) {
        int gap = Math.round(24 * getResources().getDisplayMetrics().density);
        TextView says = new TextView(this);
        says.setText(text);
        says.setTextColor(Color.WHITE);
        says.setTextSize(17);
        Button again = new Button(this);
        again.setText(R.string.again);
        again.setOnClickListener(v -> open(START));
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(gap, gap, gap, gap);
        box.addView(says);
        box.addView(again, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT));
        all.removeAllViews();
        all.addView(box);
        paint(getColor(R.color.brand));
    }

    private final class Page extends Site.Client {
        Page() {
            super(MainActivity.this);
        }

        @Override
        boolean goesToTheOther(Uri page) {
            if (page.getPath() != null && page.getPath().startsWith(Site.APP)) return false;
            startActivity(new Intent(MainActivity.this, PagesActivity.class).setData(page));
            return true;
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            if (isNew) view.clearHistory();
            isNew = false;
        }

        /** The phone closed the process of the page, almost always to make room. What was saved is saved: it starts again. */
        @Override
        public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
            all.removeAllViews();
            view.destroy();
            web = null;
            long now = SystemClock.elapsedRealtime();
            stops.removeIf(at -> now - at > 60000);
            stops.add(now);
            if (stops.size() > 2) tell(R.string.stopped);
            else if (isSeen) open(START);
            return true;
        }
    }

    // ---------------------------------------------------------------- the windows that the page opens
    private final class Windows extends WebChromeClient {
        /** Any file: many banks and phones say that a CSV is something else. The app says if it is not one. */
        @Override
        public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> answer, FileChooserParams params) {
            choose(null);
            choosing = answer;
            Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                    .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
            try {
                startActivityForResult(pick, CHOOSE);
            } catch (ActivityNotFoundException e) {
                choose(null);
            }
            return true;
        }

        @Override
        public boolean onJsAlert(WebView view, String url, String message, JsResult result) {
            new AlertDialog.Builder(MainActivity.this).setMessage(message).setPositiveButton(R.string.ok, (d, b) -> result.confirm()).setOnCancelListener(d -> result.cancel()).show();
            return true;
        }

        @Override
        public boolean onJsConfirm(WebView view, String url, String message, JsResult result) {
            new AlertDialog.Builder(MainActivity.this).setMessage(message).setPositiveButton(R.string.ok, (d, b) -> result.confirm())
                    .setNegativeButton(R.string.cancel, (d, b) -> result.cancel()).setOnCancelListener(d -> result.cancel()).show();
            return true;
        }
    }

    private void choose(Uri[] files) {
        if (choosing != null) choosing.onReceiveValue(files);
        choosing = null;
    }

    @Override
    protected void onActivityResult(int what, int result, Intent data) {
        super.onActivityResult(what, result, data);
        Uri one = result == RESULT_OK && data != null ? data.getData() : null;
        if (what == Bridge.SAVE) bridge.onWhere(one);
        else if (what == Bridge.SHARE) bridge.onShared();
        else if (what == CHOOSE) {
            ClipData several = result == RESULT_OK && data != null ? data.getClipData() : null;
            List<Uri> files = new ArrayList<>();
            if (several != null) for (int i = 0; i < several.getItemCount(); i++) files.add(several.getItemAt(i).getUri());
            else if (one != null) files.add(one);
            choose(files.isEmpty() ? null : files.toArray(new Uri[0]));
        }
    }

    // ---------------------------------------------------------------- back, and the life of the window
    private void goBack() {
        if (web == null) {
            moveTaskToBack(true);
            return;
        }
        web.evaluateJavascript(CLOSE_WINDOW, closed -> {
            if ("true".equals(closed) || web == null) return;
            if (web.canGoBack()) web.goBack();
            else moveTaskToBack(true);             // it stays ready, and coming back is immediate
        });
    }

    @Override
    @SuppressWarnings("deprecation")               // up to Android 12
    public void onBackPressed() {
        goBack();
    }

    @Override
    protected void onStart() {
        super.onStart();
        isSeen = true;
        if (web == null && all.getChildCount() == 0 && !stops.isEmpty()) open(START);
    }

    @Override
    protected void onStop() {
        isSeen = false;
        super.onStop();
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            all.removeAllViews();
            web.destroy();
            web = null;
        }
        work.shutdown();
        super.onDestroy();
    }
}
