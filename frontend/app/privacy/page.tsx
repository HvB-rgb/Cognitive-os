import Link from "next/link";
import styles from "../legal/legal.module.css";

export const metadata = {
  title: "Privacy Policy — Cognitive OS",
  description: "What Cognitive OS collects, why, and how to delete it.",
};

// Meta App Review requires a publicly reachable privacy policy URL. The
// contents below describe what the system actually stores — checked against
// the database schema rather than written generically, because a policy that
// doesn't match the implementation is worse than none.
const LAST_UPDATED = "14 August 2026";

export default function PrivacyPage() {
  return (
    <main className={styles.wrap}>
      <Link href="/" className={styles.back}>← Cognitive OS</Link>
      <h1>Privacy Policy</h1>
      <p className={styles.updated}>Last updated {LAST_UPDATED}</p>

      <p>
        Cognitive OS is a personal knowledge tool. You send it things you want to
        remember — links, notes, voice messages — and it organises them for you.
        This page describes exactly what is stored and how to get rid of it.
      </p>

      <h2>What we collect</h2>
      <ul>
        <li>
          <strong>Account details.</strong> Your email address, first and last
          name, and date of birth when you sign up. If you connect through
          Telegram or Instagram, we store the numeric account ID that service
          gives us so we know which captures are yours.
        </li>
        <li>
          <strong>What you send us.</strong> The links, text and voice notes you
          capture. For links we also fetch and store the page or post content —
          for an Instagram Reel, that means the caption, engagement counts, a
          transcript of the audio, and descriptions of a few sampled frames.
        </li>
        <li>
          <strong>What we derive.</strong> A title, summary, key points, topic
          labels and a category for each item, produced automatically.
        </li>
        <li>
          <strong>Your profile.</strong> If you provide it: your occupation, what
          you want to learn, and your interests. This is used only to decide how
          to file what you save.
        </li>
        <li>
          <strong>Stored website credentials.</strong> If you use the credentials
          feature, we store site names, email addresses and passwords you enter.
          These are encrypted at rest, but the encryption is reversible by
          design so the feature can show you the password again. Treat this as
          you would any password manager you do not control, and do not store
          credentials you cannot afford to have exposed.
        </li>
      </ul>

      <h2>Who else sees it</h2>
      <p>
        We do not sell your data or use it for advertising. It is shared only
        with the services needed to run the product:
      </p>
      <ul>
        <li>
          <strong>Groq</strong> — the text of what you capture, audio for
          transcription, and sampled video frames, so summaries and categories
          can be generated. Sent per item, not retained by us for training.
        </li>
        <li>
          <strong>OpenAI</strong> — the same text, but only as a fallback when
          Groq is unavailable.
        </li>
        <li>
          <strong>Supabase</strong> — our database provider, where everything
          above is stored.
        </li>
        <li>
          <strong>Telegram and Instagram</strong> — if you capture through them,
          your messages pass through their systems under their own policies.
        </li>
      </ul>

      <h2>How long we keep it</h2>
      <p>
        Until you delete it. Entries stay in your account indefinitely so you can
        search them later; that is the point of the product. Deleting your
        account removes them.
      </p>

      <h2>Deleting your data</h2>
      <p>
        You can delete individual entries at any time from the dashboard. To
        remove your account and everything in it, see{" "}
        <Link href="/data-deletion">Data Deletion</Link>.
      </p>

      <h2>Security</h2>
      <p>
        Access is scoped per account: every request is checked against the
        signed-in user, and entries are isolated by row-level security in the
        database. Stored website passwords are encrypted at rest. No system is
        perfectly secure, and we would rather say that plainly than imply
        otherwise.
      </p>

      <h2>Children</h2>
      <p>
        Cognitive OS is not intended for anyone under 13, and we do not knowingly
        collect their information.
      </p>

      <h2>Changes</h2>
      <p>
        If this policy changes materially we will update the date above. Continued
        use after a change means you accept it.
      </p>

      <h2>Contact</h2>
      <p>
        Questions or deletion requests:{" "}
        <a href="mailto:harshvardhanbagri904@gmail.com">
          harshvardhanbagri904@gmail.com
        </a>
      </p>
    </main>
  );
}
