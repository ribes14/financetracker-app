package financetracker.testbank;

import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;

import java.util.ArrayList;

/** `am start -n financetracker.testbank/.Share --es to PACKAGE --ei files 2`: shares that many invented statements with the app. */
public final class Share extends Activity {
    @Override
    protected void onCreate(Bundle before) {
        super.onCreate(before);
        if (getIntent().getBooleanExtra("stay", false)) return;                    // only to be on the screen
        ArrayList<Uri> files = new ArrayList<>();
        for (int i = 1; i <= getIntent().getIntExtra("files", 1); i++) files.add(Uri.parse("content://financetracker.testbank.statements/" + i));
        Intent send = new Intent(files.size() > 1 ? Intent.ACTION_SEND_MULTIPLE : Intent.ACTION_SEND).setType("text/csv").setPackage(getIntent().getStringExtra("to"));
        if (files.size() > 1) send.putParcelableArrayListExtra(Intent.EXTRA_STREAM, files);
        else send.putExtra(Intent.EXTRA_STREAM, files.get(0));
        ClipData all = ClipData.newRawUri("statements", files.get(0));
        for (Uri file : files.subList(1, files.size())) all.addItem(new ClipData.Item(file));
        send.setClipData(all);
        send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        startActivity(send);
        finish();
    }
}
