package xyz.dreaminastudio.app;

import android.app.Activity;
import android.content.pm.ActivityInfo;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.webkit.WebChromeClient;
import android.widget.FrameLayout;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.core.view.WindowInsetsControllerCompat;
import com.getcapacitor.Bridge;
import com.getcapacitor.BridgeWebChromeClient;

/**
 * Extends Capacitor's BridgeWebChromeClient (preserving native photo/video/file
 * pickers and permissions) while implementing real native fullscreen playback
 * for HTML5 <video> elements.
 */
public final class DreaminaWebChromeClient extends BridgeWebChromeClient {

    private final Activity activity;
    private View customView;
    private CustomViewCallback customViewCallback;
    private FrameLayout fullscreenContainer;
    private int savedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED;

    public DreaminaWebChromeClient(Bridge bridge) {
        super(bridge);
        this.activity = bridge.getActivity();
    }

    public boolean isFullscreen() {
        return customView != null;
    }

    public void exitFullscreen() {
        if (customView != null) {
            onHideCustomView();
        }
    }

    /** Videos without a poster show their own first frame instead of WebView's grey play artwork. */
    @Override
    public Bitmap getDefaultVideoPoster() {
        return Bitmap.createBitmap(1, 1, Bitmap.Config.ARGB_8888);
    }

    @Override
    public void onShowCustomView(View view, CustomViewCallback callback) {
        if (customView != null) {
            callback.onCustomViewHidden();
            return;
        }
        activity.runOnUiThread(() -> {
            customView = view;
            customViewCallback = callback;
            savedOrientation = activity.getRequestedOrientation();

            FrameLayout decor = (FrameLayout) activity.getWindow().getDecorView();
            fullscreenContainer = new FrameLayout(activity);
            fullscreenContainer.setBackgroundColor(Color.BLACK);
            fullscreenContainer.addView(
                view,
                new FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT
                )
            );
            decor.addView(
                fullscreenContainer,
                new FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT
                )
            );

            Window window = activity.getWindow();
            WindowInsetsControllerCompat controller = WindowCompat.getInsetsController(window, decor);
            controller.setSystemBarsBehavior(WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            controller.hide(WindowInsetsCompat.Type.systemBars());
            activity.setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR);
        });
    }

    @Override
    public void onHideCustomView() {
        if (customView == null) {
            return;
        }
        activity.runOnUiThread(() -> {
            FrameLayout decor = (FrameLayout) activity.getWindow().getDecorView();
            if (fullscreenContainer != null) {
                fullscreenContainer.removeAllViews();
                decor.removeView(fullscreenContainer);
                fullscreenContainer = null;
            }
            customView = null;
            CustomViewCallback cb = customViewCallback;
            customViewCallback = null;
            if (cb != null) {
                try {
                    cb.onCustomViewHidden();
                } catch (Exception ignored) {
                    // Already hidden.
                }
            }
            Window window = activity.getWindow();
            WindowInsetsControllerCompat controller = WindowCompat.getInsetsController(window, decor);
            controller.show(WindowInsetsCompat.Type.systemBars());
            activity.setRequestedOrientation(savedOrientation);
        });
    }
}
