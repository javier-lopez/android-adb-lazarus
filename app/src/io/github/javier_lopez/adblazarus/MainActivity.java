package io.github.javier_lopez.adblazarus;

import android.app.Activity;
import android.os.Bundle;
import android.widget.ScrollView;
import android.widget.TextView;

/** Opening the app runs the check once, arms every trigger and shows what the checks did. */
public final class MainActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        Enabler.run(this, "opened");
        Enabler.arm(this, "opened");
        TextView text = new TextView(this);
        text.setPadding(32, 32, 32, 32);
        text.setTextSize(13);
        text.setText("Keeps USB and wireless debugging on: at boot, when wifi connects,\n"
                + "every 2 minutes (service) and every 5 minutes (alarm).\n\n"
                + "Last check: " + Enabler.prefs(this).getString("last", "none") + "\n\n"
                + Enabler.prefs(this).getString("lines", ""));
        ScrollView scroll = new ScrollView(this);
        scroll.setFitsSystemWindows(true);
        scroll.addView(text);
        setContentView(scroll);
    }
}
