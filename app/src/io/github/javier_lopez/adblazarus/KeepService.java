package io.github.javier_lopez.adblazarus;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;

/**
 * The quick trigger: it stays up, is told by the system when a wifi network connects, and
 * checks every two minutes besides.
 */
public final class KeepService extends Service {
    private static final String CHANNEL = "keep";
    private static final long TICK_MS = 2 * 60 * 1000L;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private ConnectivityManager.NetworkCallback callback;
    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            Enabler.run(KeepService.this, "tick");
            handler.postDelayed(this, TICK_MS);
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel(CHANNEL, "ADB Lazarus", NotificationManager.IMPORTANCE_MIN));
        callback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(Network network) {
                // Android switches wireless debugging off while the network changes; ask for it
                // again once the new network has settled, twice to cover a slow hand-over.
                handler.postDelayed(() -> Enabler.run(KeepService.this, "wifi-up"), 4_000L);
                handler.postDelayed(() -> Enabler.run(KeepService.this, "wifi-up"), 20_000L);
            }
        };
        getSystemService(ConnectivityManager.class).registerNetworkCallback(
                new NetworkRequest.Builder()
                        .addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build(),
                callback);
        handler.postDelayed(tick, TICK_MS);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        Notification n = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
                .setContentTitle("ADB Lazarus")
                .setContentText("Keeps USB and wireless debugging on")
                .setOngoing(true)
                .build();
        startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        String why = intent == null ? "restart" : intent.getStringExtra("why");
        Enabler.run(this, "service(" + why + ")");
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        getSystemService(ConnectivityManager.class).unregisterNetworkCallback(callback);
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
