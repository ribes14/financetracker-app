package financetracker.ondevice;

import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;

/**
 * What other apps share with this one. It is kept in a folder of the app until the page says that it has it: the permission to read
 * the original ends soon, and the phone can close the app in between. Each one is two files: 7.name and 7.bytes.
 */
final class Inbox {
    private static final int MOST_FILES = 30, MOST_BYTES = 50 * 1024 * 1024;       // the limits of the app (app.py)
    private static final String TEXT = "shared-text.csv";                          // some banks share the CSV as a text

    private final Context context;
    private final File folder;
    private boolean failed;

    Inbox(Context context) {
        this.context = context;
        folder = new File(context.getFilesDir(), "shared");
    }

    static boolean isShared(Intent intent) {
        boolean again = (intent.getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0;
        return !again && (Intent.ACTION_SEND.equals(intent.getAction()) || Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction()));
    }

    synchronized void take(Intent intent) {
        try {
            List<Uri> files = files(intent);
            String text = intent.getStringExtra(Intent.EXTRA_TEXT);
            if (files.isEmpty() && text != null) keep(TEXT, new ByteArrayInputStream(text.getBytes(StandardCharsets.UTF_8)));
            else if (files.isEmpty()) failed = true;
            for (Uri file : files) keep(nameOf(file), context.getContentResolver().openInputStream(file));
        } catch (IOException | RuntimeException e) {                               // another app can send anything
            failed = true;
        }
    }

    @SuppressWarnings("deprecation")               // the new way of reading them needs Android 13
    private List<Uri> files(Intent intent) {
        List<Uri> found = new ArrayList<>();
        if (Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction())) {
            ArrayList<Uri> all = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (all != null) found.addAll(all);
        } else {
            Uri one = intent.getParcelableExtra(Intent.EXTRA_STREAM);
            if (one != null) found.add(one);
        }
        // Only what another app hands over, never a path: it could be one of this app
        String mine = context.getPackageName() + ".";
        for (Uri file : found) {
            if (!ContentResolver.SCHEME_CONTENT.equals(file.getScheme()) || file.getAuthority() == null || file.getAuthority().startsWith(mine)) throw new IllegalArgumentException("not a shared file");
        }
        return found;
    }

    private String nameOf(Uri file) {
        try (Cursor found = context.getContentResolver().query(file, new String[] {OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (found != null && found.moveToFirst() && found.getString(0) != null) return found.getString(0);
        } catch (RuntimeException e) { /* it has no name */ }
        return "shared.csv";
    }

    private void keep(String name, InputStream from) throws IOException {
        if (from == null) throw new IOException("empty");
        Files.createDirectories(folder.toPath());
        List<File> before = waiting();
        if (before.size() >= MOST_FILES) throw new IOException("too many");
        int number = before.isEmpty() ? 1 : numberOf(before.get(before.size() - 1)) + 1;
        File bytes = new File(folder, number + ".bytes"), part = new File(folder, "part");
        try (InputStream in = from; OutputStream out = Files.newOutputStream(part.toPath())) {
            byte[] some = new byte[65536];
            int all = 0;
            for (int n; (n = in.read(some)) != -1; out.write(some, 0, n)) if ((all += n) > MOST_BYTES) throw new IOException("too large");
        }
        Files.write(new File(folder, number + ".name").toPath(), name.getBytes(StandardCharsets.UTF_8));
        if (!part.renameTo(bytes)) throw new IOException("not kept");             // only now it counts
    }

    private static int numberOf(File file) {
        return Integer.parseInt(file.getName().replace(".bytes", ""));
    }

    synchronized List<File> waiting() {
        File[] all = folder.listFiles((where, name) -> name.matches("\\d+\\.bytes"));
        List<File> found = all == null ? new ArrayList<>() : new ArrayList<>(List.of(all));
        found.sort((a, b) -> numberOf(a) - numberOf(b));
        return found;
    }

    static String nameOf(File kept) throws IOException {
        return new String(Files.readAllBytes(new File(kept.getParentFile(), numberOf(kept) + ".name").toPath()), StandardCharsets.UTF_8);
    }

    /** Whether something could not be read since the last time it was asked. */
    synchronized boolean failed() {
        boolean was = failed;
        failed = false;
        return was;
    }

    synchronized void forget(List<File> files) {
        for (File file : files) {
            new File(folder, numberOf(file) + ".name").delete();
            file.delete();
        }
    }
}
