package com.wrongbook.app;

import android.Manifest;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.ProgressBar;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout;

import com.chaquo.python.Python;
import com.chaquo.python.PyObject;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;

public class MainActivity extends AppCompatActivity {

    private static final String TAG = "WrongBook";
    private static final int SERVER_PORT = 8080;
    private static final String BASE_URL = "http://127.0.0.1:" + SERVER_PORT;
    private static final int CAMERA_PERM_CODE = 100;

    private WebView webView;
    private ProgressBar progressBar;
    private SwipeRefreshLayout swipeRefresh;
    private boolean serverReady = false;
    private boolean retried = false;
    private Python pythonEnv;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        progressBar = findViewById(R.id.progressBar);
        swipeRefresh = findViewById(R.id.swipeRefresh);
        webView = findViewById(R.id.webView);

        setupWebView();
        requestCameraPermission();
        startPythonServer();
    }

    private void setupWebView() {
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowContentAccess(true);
        settings.setDatabaseEnabled(true);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        settings.setUserAgentString(settings.getUserAgentString() + " WrongBookApp/1.0");

        // File upload / camera support
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(PermissionRequest request) {
                request.grant(request.getResources());
            }

            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<android.net.Uri[]> filePathCallback,
                                             FileChooserParams params) {
                // Launch camera / file picker
                return super.onShowFileChooser(view, filePathCallback, params);
            }
        });

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                progressBar.setVisibility(ProgressBar.GONE);
                swipeRefresh.setRefreshing(false);
                serverReady = true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                super.onReceivedError(view, request, error);
                if (!retried) {
                    retried = true;
                    new Handler(Looper.getMainLooper()).postDelayed(() -> {
                        webView.loadUrl(BASE_URL);
                    }, 2000);
                }
            }
        });

        swipeRefresh.setOnRefreshListener(() -> webView.reload());
    }

    private void requestCameraPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{Manifest.permission.CAMERA}, CAMERA_PERM_CODE);
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, @NonNull String[] permissions,
                                           @NonNull int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == CAMERA_PERM_CODE && grantResults.length > 0
                && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            Toast.makeText(this, "相机权限已开启，可拍照上传错题", Toast.LENGTH_SHORT).show();
        }
    }

    private void startPythonServer() {
        new Thread(() -> {
            try {
                // 初始化 Python 环境
                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(this));
                }
                pythonEnv = Python.getInstance();

                // 设置数据存储路径（应用内部存储）
                File dataDir = new File(getFilesDir(), "wrongbook_data");
                if (!dataDir.exists()) dataDir.mkdirs();

                // 获取 Python 模块并启动服务器
                PyObject serverModule = pythonEnv.getModule("server");
                String appDir = getFilesDir().getAbsolutePath();

                // 在后台线程中启动 Flask 服务器
                serverModule.callAttr("start_server", appDir, SERVER_PORT);

                runOnUiThread(() -> {
                    Toast.makeText(this, "错题本服务已启动", Toast.LENGTH_SHORT).show();
                    webView.loadUrl(BASE_URL);
                });

            } catch (Exception e) {
                Log.e(TAG, "启动服务器失败", e);
                runOnUiThread(() -> {
                    progressBar.setVisibility(ProgressBar.GONE);
                    new AlertDialog.Builder(this)
                        .setTitle("启动失败")
                        .setMessage("Python 服务器启动失败: " + e.getMessage())
                        .setPositiveButton("重试", (d, w) -> startPythonServer())
                        .setNegativeButton("退出", (d, w) -> finish())
                        .show();
                });
            }
        }).start();
    }

    @Override
    public void onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack();
        } else {
            new AlertDialog.Builder(this)
                .setTitle("退出应用")
                .setMessage("确定要退出错题本吗？")
                .setPositiveButton("退出", (d, w) -> super.onBackPressed())
                .setNegativeButton("继续使用", null)
                .show();
        }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        if (pythonEnv != null) {
            try {
                pythonEnv.getModule("server").callAttr("stop_server");
            } catch (Exception ignored) {}
        }
    }
}