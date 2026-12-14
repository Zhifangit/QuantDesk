package com.quantdesk.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.DialogInterface;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.JavascriptInterface;
import android.widget.EditText;
import android.widget.ProgressBar;
import android.widget.RelativeLayout;
import android.widget.Toast;

/**
 * QuantDesk 通用 WebView 壳。
 *
 * 本壳不包含任何写死的线上链接或密钥。部署者首次启动时填入自己的
 * QuantDesk 线上地址（含必要的鉴权参数，如 sharecode），App 会保存到本地
 * SharedPreferences，之后每次启动直接加载。长按页面可重新配置地址。
 *
 * 这样同一份壳源码可以被任何人构建使用，各自的后端地址互不干扰。
 */
public class MainActivity extends Activity {
    private static final String PREF = "quantdesk_shell";
    private static final String KEY_URL = "backend_url";
    private static final String DEFAULT_HINT = "https://your-domain.example/?sharecode=YOUR_CODE";
    // 状态栏/顶栏统一色：与网页 --surface-card-white 对齐（浅#ffffff/深#171717），避免割裂
    private static final int BAR_LIGHT = Color.parseColor("#ffffff");
    private static final int BAR_DARK = Color.parseColor("#171717");

    private WebView web;
    private SharedPreferences prefs;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        if (getActionBar() != null) getActionBar().hide();
        getWindow().setStatusBarColor(BAR_DARK);
        getWindow().setNavigationBarColor(BAR_DARK);
        getWindow().setBackgroundDrawableResource(android.R.color.black);
        prefs = getSharedPreferences(PREF, Context.MODE_PRIVATE);

        final RelativeLayout root = new RelativeLayout(this);
        root.setBackgroundColor(BAR_DARK);

        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);          // localStorage：主题/缩放偏好
        s.setDatabaseEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setSupportZoom(false);                // 关闭原生缩放，页面自带 zoom.js 双指缩放
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setUserAgentString(s.getUserAgentString() + " QuantDeskShell/1.0");

        // Cookie 持久化：若后端在首次访问时用 query 参数鉴权并种 cookie，App 内导航需保留
        CookieManager.getInstance().setAcceptCookie(true);

        // JS 桥接：网页切换主题时同步状态栏/导航栏颜色，实现沉浸式
        web.addJavascriptInterface(new Object() {
            @JavascriptInterface
            public void setTheme(String theme) {
                runOnUiThread(new Runnable() {
                    @Override public void run() {
                        boolean light = "light".equals(theme);
                        int bar = light ? BAR_LIGHT : BAR_DARK;
                        getWindow().setStatusBarColor(bar);
                        getWindow().setNavigationBarColor(bar);
                        // 浅色状态栏配深色图标（Android 6+）
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                            android.view.View decor = getWindow().getDecorView();
                            int flags = decor.getSystemUiVisibility();
                            if (light) flags |= android.view.View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
                            else flags &= ~android.view.View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
                            decor.setSystemUiVisibility(flags);
                        }
                        root.setBackgroundColor(light ? BAR_LIGHT : BAR_DARK);
                    }
                });
            }
        }, "QuantDeskBridge");

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, String url) {
                // 页面内部导航留在 WebView；外部协议（tel/mailto 等）交给系统
                return !(url.startsWith("http://") || url.startsWith("https://"));
            }
        });

        final ProgressBar bar = new ProgressBar(this);
        bar.setIndeterminate(true);
        web.setWebChromeClient(new WebChromeClient() {
            @Override public void onProgressChanged(WebView v, int p) {
                bar.setVisibility(p >= 100 ? View.GONE : View.VISIBLE);
            }
        });

        // 长按页面可重新配置后端地址
        web.setOnLongClickListener(new View.OnLongClickListener() {
            @Override public boolean onLongClick(View v) { promptUrl(); return true; }
        });

        root.addView(web, new RelativeLayout.LayoutParams(
                RelativeLayout.LayoutParams.MATCH_PARENT,
                RelativeLayout.LayoutParams.MATCH_PARENT));
        RelativeLayout.LayoutParams bp = new RelativeLayout.LayoutParams(
                RelativeLayout.LayoutParams.WRAP_CONTENT,
                RelativeLayout.LayoutParams.WRAP_CONTENT);
        bp.addRule(RelativeLayout.CENTER_IN_PARENT);
        root.addView(bar, bp);
        setContentView(root);

        String url = prefs.getString(KEY_URL, "");
        if (url == null || url.trim().isEmpty()) {
            promptUrl();
        } else {
            web.loadUrl(url.trim());
        }
    }

    /** 弹出输入框让部署者填入自己的线上链接 */
    private void promptUrl() {
        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        input.setHint(DEFAULT_HINT);
        input.setText(prefs.getString(KEY_URL, ""));
        int pad = (int) (16 * getResources().getDisplayMetrics().density);
        input.setPadding(pad, pad, pad, pad);

        new AlertDialog.Builder(this)
                .setTitle("配置 QuantDesk 线上地址")
                .setMessage("填入你自己的 QuantDesk 线上链接（含必要的鉴权参数）。\n长按页面可随时重新配置。")
                .setView(input)
                .setCancelable(false)
                .setPositiveButton("打开", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int which) {
                        String url = input.getText().toString().trim();
                        if (!url.startsWith("http://") && !url.startsWith("https://")) {
                            Toast.makeText(MainActivity.this, "请输入 http(s) 开头的地址", Toast.LENGTH_SHORT).show();
                            promptUrl();
                            return;
                        }
                        prefs.edit().putString(KEY_URL, url).apply();
                        web.loadUrl(url);
                    }
                })
                .setNegativeButton("退出", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int which) { finish(); }
                })
                .show();
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        if (web != null) { web.destroy(); web = null; }
        super.onDestroy();
    }
}
