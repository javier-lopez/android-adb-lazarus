package io.github.javier_lopez.adblazarus;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** At boot (and after an update of this app): write the switches and arm every trigger. */
public final class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        Enabler.run(context, "boot");
        Enabler.arm(context, "boot");
    }
}
