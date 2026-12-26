package financetracker.ondevice;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.Insets;
import android.os.Build;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;

/** The edges of the screen: nothing goes under the bars, the camera or the keyboard, and they have the colour of the page. */
final class Screen {
    private Screen() {}

    @SuppressWarnings("deprecation")               // the colours of the bars: from Android 15 they are always transparent
    static void fit(Activity activity, View all) {
        Window window = activity.getWindow();
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return;                  // Android 10 leaves the room by itself
        window.setDecorFitsSystemWindows(false);
        window.setStatusBarColor(Color.TRANSPARENT);
        window.setNavigationBarColor(Color.TRANSPARENT);
        window.setNavigationBarContrastEnforced(false);
        window.getAttributes().layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
        all.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets taken = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            view.setPadding(taken.left, taken.top, taken.right, taken.bottom);
            return WindowInsets.CONSUMED;          // the page would leave the room again
        });
    }

    @SuppressWarnings("deprecation")               // the only way in Android 10
    static void colour(Activity activity, View all, int colour) {
        boolean isLight = Color.luminance(colour) > 0.4;
        Window window = activity.getWindow();
        all.setBackgroundColor(colour);
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            window.setStatusBarColor(colour);
            window.setNavigationBarColor(colour);
            window.getDecorView().setSystemUiVisibility(isLight ? View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR : 0);
            return;
        }
        int dark = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
        window.getInsetsController().setSystemBarsAppearance(isLight ? dark : 0, dark);
    }
}
