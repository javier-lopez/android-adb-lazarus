package io.github.javier_lopez.adblazarus;

import android.app.job.JobParameters;
import android.app.job.JobService;

/** The slow safety net: write the switches and set the other triggers up again. */
public final class KeepJob extends JobService {
    @Override
    public boolean onStartJob(JobParameters params) {
        boolean wifiJob = params.getJobId() == Enabler.JOB_ON_WIFI;
        Enabler.run(this, wifiJob ? "job-wifi" : "job-timer");
        if (wifiJob) {
            Enabler.scheduleOnWifi(this, Enabler.WIFI_RECHECK_MS);
        }
        Enabler.armAlarm(this);
        Enabler.ensureService(this, "job");
        return false;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return false;
    }
}
