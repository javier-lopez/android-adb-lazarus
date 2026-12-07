package io.github.javier_lopez.adblazarus;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.Log;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/**
 * Keeps the phone reachable by adb over wifi. Android switches wireless debugging off at every
 * reboot and at every wifi network change, and stops adbd altogether when USB debugging is off
 * too; this writes both switches back on.
 *
 * Four independent triggers call {@link #run}, because MagicOS holds each of them back in its
 * own way: the boot receiver, a foreground service (wifi callback plus a 2 minute tick), an
 * exact alarm every 5 minutes that also restarts the service, and two persisted jobs (MagicOS
 * releases jobs in batches about every 25 minutes: a safety net, not a quick reaction).
 */
final class Enabler {
    static final String TAG = "AdbLazarus";
    static final String PREFS = "log";
    static final int JOB_PERIODIC = 1;
    static final int JOB_ON_WIFI = 2;
    static final long WIFI_RECHECK_MS = 3 * 60 * 1000L;
    static final long ALARM_MS = 5 * 60 * 1000L;

    private Enabler() {}

    /** Writes the two switches when needed and returns one line saying what it found and did. */
    static String run(Context c, String why) {
        ContentResolver r = c.getContentResolver();
        boolean wifi = onWifi(c);
        int usb = Settings.Global.getInt(r, "adb_enabled", 0);
        int wireless = Settings.Global.getInt(r, "adb_wifi_enabled", 0);
        String did = "";
        try {
            // USB debugging keeps adbd (and a fixed port opened with `adb tcpip`) alive while
            // wireless debugging is off.
            if (usb != 1) {
                Settings.Global.putInt(r, "adb_enabled", 1);
                did += " usb-debugging:on";
            }
            // Android refuses wireless debugging without wifi, so it is only asked for on wifi.
            if (wifi && wireless != 1) {
                Settings.Global.putInt(r, "adb_wifi_enabled", 1);
                did += " wireless-debugging:on";
            }
        } catch (SecurityException e) {
            did = " REFUSED: grant WRITE_SECURE_SETTINGS from adb";
        }
        String line = stamp() + " " + why + ": wifi=" + wifi + " usb=" + usb + " wireless="
                + wireless + " ->" + (did.isEmpty() ? " nothing to do" : did);
        Log.i(TAG, line);
        prefs(c).edit().putString("last", line).apply();
        // The screen keeps what changed something and the rare triggers, not every quiet tick.
        if (!did.isEmpty() || why.equals("boot") || why.equals("opened")) {
            remember(c, line);
        }
        return line;
    }

    static boolean onWifi(Context c) {
        ConnectivityManager cm = c.getSystemService(ConnectivityManager.class);
        for (Network n : cm.getAllNetworks()) {
            NetworkCapabilities caps = cm.getNetworkCapabilities(n);
            if (caps != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                return true;
            }
        }
        return false;
    }

    /** Everything a trigger sets up again: the jobs, the alarm and the foreground service. */
    static void arm(Context c, String why) {
        schedule(c);
        armAlarm(c);
        ensureService(c, why);
    }

    /**
     * Two jobs the system keeps across reboots: one every 15 minutes whatever the network, one
     * that runs when wifi is there and asks for itself again a few minutes later.
     */
    static void schedule(Context c) {
        JobScheduler js = c.getSystemService(JobScheduler.class);
        ComponentName job = new ComponentName(c, KeepJob.class);
        if (js.getPendingJob(JOB_PERIODIC) == null) {
            js.schedule(new JobInfo.Builder(JOB_PERIODIC, job)
                    .setPeriodic(15 * 60 * 1000L)
                    .setPersisted(true)
                    .build());
        }
        if (js.getPendingJob(JOB_ON_WIFI) == null) {
            scheduleOnWifi(c, 0);
        }
    }

    static void scheduleOnWifi(Context c, long delayMs) {
        JobScheduler js = c.getSystemService(JobScheduler.class);
        js.schedule(new JobInfo.Builder(JOB_ON_WIFI, new ComponentName(c, KeepJob.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED)
                .setMinimumLatency(delayMs)
                .setPersisted(true)
                .build());
    }

    /** One exact alarm, re-armed by its own receiver: the trigger with no process to kill. */
    static void armAlarm(Context c) {
        AlarmManager am = c.getSystemService(AlarmManager.class);
        PendingIntent pi = PendingIntent.getBroadcast(c, 0, new Intent(c, AlarmReceiver.class),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        long at = SystemClock.elapsedRealtime() + ALARM_MS;
        if (am.canScheduleExactAlarms()) {
            am.setExactAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, pi);
        } else {
            am.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, pi);
        }
    }

    /** Starts the foreground service; a refusal by the system is written on the screen. */
    static void ensureService(Context c, String why) {
        try {
            c.startForegroundService(new Intent(c, KeepService.class).putExtra("why", why));
        } catch (IllegalStateException | SecurityException e) {
            String line = stamp() + " " + why + ": service NOT started: " + e;
            Log.w(TAG, line);
            remember(c, line);
        }
    }

    static String stamp() {
        return new SimpleDateFormat("MM-dd HH:mm:ss", Locale.US).format(new Date());
    }

    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    /** Keeps the last 40 lines for the screen of the app. */
    static void remember(Context c, String line) {
        String[] kept = (line + "\n" + prefs(c).getString("lines", "")).split("\n");
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < kept.length && i < 40; i++) {
            sb.append(kept[i]).append('\n');
        }
        prefs(c).edit().putString("lines", sb.toString()).apply();
    }
}
