import Link from "next/link";
import styles from "../legal/legal.module.css";

export const metadata = {
  title: "Data Deletion — Cognitive OS",
  description: "How to delete your Cognitive OS account and everything in it.",
};

const LAST_UPDATED = "14 August 2026";

// Meta App Review requires either a Data Deletion Instructions URL or a
// Data Deletion Callback. This page satisfies the first; the callback lives at
// POST /api/instagram/data-deletion for the second, since Meta sends automated
// deletion requests there when a user removes the app.
export default function DataDeletionPage() {
  return (
    <main className={styles.wrap}>
      <Link href="/" className={styles.back}>← Cognitive OS</Link>
      <h1>Data Deletion</h1>
      <p className={styles.updated}>Last updated {LAST_UPDATED}</p>

      <p>
        You can remove your data from Cognitive OS at any time. There are three
        ways, depending on how much you want gone.
      </p>

      <h2>1. Delete a single entry</h2>
      <p>
        Open the entry in your dashboard and delete it. It is removed
        immediately, along with everything derived from it — summary, topics and
        category.
      </p>

      <h2>2. Delete your whole account</h2>
      <p>
        Email{" "}
        <a href="mailto:harshvardhanbagri904@gmail.com?subject=Delete%20my%20Cognitive%20OS%20account">
          harshvardhanbagri904@gmail.com
        </a>{" "}
        from the address on your account, with the subject{" "}
        <code>Delete my Cognitive OS account</code>.
      </p>
      <p>
        Everything is deleted within 30 days: your profile, every entry and its
        original content, your categories, any stored website credentials, and
        your Telegram or Instagram account link. Deletion is permanent and we
        cannot restore it afterwards.
      </p>

      <h2>3. Remove the Instagram connection</h2>
      <p>
        If you connected through Instagram, removing Cognitive OS from{" "}
        <strong>Instagram → Settings → Apps and websites</strong> revokes our
        access and tells us to delete the data associated with that connection.
        That happens automatically — you do not need to email us as well.
      </p>
      <p>
        This removes the Instagram link and anything captured through it. If you
        also have an email account with entries captured elsewhere, use option 2
        for those.
      </p>

      <div className={styles.note}>
        <p style={{ margin: 0 }}>
          <strong>What we keep, briefly.</strong> Deletion requests themselves are
          logged — the date and the account — so we can show a request was
          honoured. That log contains no captured content.
        </p>
      </div>

      <h2>Questions</h2>
      <p>
        <a href="mailto:harshvardhanbagri904@gmail.com">
          harshvardhanbagri904@gmail.com
        </a>
        . See also our <Link href="/privacy">Privacy Policy</Link>.
      </p>
    </main>
  );
}
