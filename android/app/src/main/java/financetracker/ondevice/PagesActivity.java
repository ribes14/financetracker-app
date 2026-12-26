package financetracker.ondevice;

import android.app.Activity;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.window.OnBackInvokedDispatcher;

/** Help, privacy and licences, that are pages of the same site. Without scripts, and without the data: that is in the other window. */
public final class PagesActivity extends Activity {
    private WebView web;

    @Override
    protected void onCreate(Bundle before) {
        super.onCreate(before);
        Uri page = getIntent().getData();
        if (page == null || !Site.isMine(page)) {
            finish();
            return;
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) getOnBackInvokedDispatcher().registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::goBack);
        LinearLayout all = new LinearLayout(this);
        all.setOrientation(LinearLayout.VERTICAL);
        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        TextView back = text("←  " + getString(R.string.back), 16);
        back.setOnClickListener(v -> finish());
        back.setBackgroundResource(android.R.drawable.list_selector_background);
        bar.addView(back, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        bar.addView(text(getString(R.string.installed, MainActivity.version(this)), 13));
        all.addView(bar);
        web = new WebView(this);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.getSettings().setSafeBrowsingEnabled(false);
        web.setWebViewClient(new Site.Client(this) {
            @Override
            boolean goesToTheOther(Uri to) {
                if (to.getPath() == null || !to.getPath().startsWith(Site.APP)) return false;
                finish();                          // the app is behind
                return true;
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                finish();
                return true;
            }
        });
        all.addView(web, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1));
        setContentView(all);
        Screen.fit(this, all);
        Screen.colour(this, all, getColor(R.color.brand));
        web.loadUrl(page.toString());
    }

    private TextView text(String what, int size) {
        int gap = Math.round(16 * getResources().getDisplayMetrics().density);
        TextView made = new TextView(this);
        made.setText(what);
        made.setTextSize(size);
        made.setTextColor(Color.WHITE);
        made.setPadding(gap, gap, gap, gap);
        return made;
    }

    private void goBack() {
        if (web != null && web.canGoBack()) web.goBack();
        else finish();
    }

    @Override
    @SuppressWarnings("deprecation")               // up to Android 12
    public void onBackPressed() {
        goBack();
    }

    @Override
    protected void onDestroy() {
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
