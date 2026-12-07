package io.github.javier_lopez.adblazarus;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Every five minutes: write the switches, bring the service back if it died, arm the next. */
public final class AlarmReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        Enabler.run(context, "alarm");
        Enabler.arm(context, "alarm");
    }
}
