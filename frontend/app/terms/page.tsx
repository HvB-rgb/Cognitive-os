import Link from "next/link";
import styles from "../legal/legal.module.css";

export const metadata = {
  title: "Terms of Service — Cognitive OS",
  description: "The terms you agree to when using Cognitive OS.",
};

const LAST_UPDATED = "14 August 2026";

export default function TermsPage() {
  return (
    <main className={styles.wrap}>
      <Link href="/" className={styles.back}>← Cognitive OS</Link>
      <h1>Terms of Service</h1>
      <p className={styles.updated}>Last updated {LAST_UPDATED}</p>

      <p>
        By using Cognitive OS you agree to these terms. If you do not, please
        stop using it.
      </p>

      <h2>What this is</h2>
      <p>
        A personal knowledge tool. You capture links, notes and voice messages;
        it organises, summarises and helps you find them later. It is an
        early-stage product run by one person, and is provided as-is.
      </p>

      <h2>Your account</h2>
      <ul>
        <li>You are responsible for what happens under your account.</li>
        <li>
          Do not share your dashboard token — it grants full access to your data.
        </li>
        <li>
          One person per account. Do not capture on behalf of someone who has not
          agreed to these terms.
        </li>
      </ul>

      <h2>What you may not do</h2>
      <ul>
        <li>
          Capture content you have no right to — anything illegal, or material
          you are not permitted to store.
        </li>
        <li>
          Attempt to access another user&apos;s entries, or probe the service for
          vulnerabilities without telling us first.
        </li>
        <li>
          Automate capture at a volume that degrades the service for others.
        </li>
        <li>
          Use it to re-publish or redistribute other people&apos;s content.
          Captures are for your own reference.
        </li>
      </ul>

      <h2>Your content</h2>
      <p>
        What you capture stays yours. We claim no ownership. We store and process
        it only to provide the service — organising it, summarising it, and
        showing it back to you. See the{" "}
        <Link href="/privacy">Privacy Policy</Link> for detail.
      </p>

      <h2>Automated processing</h2>
      <p>
        Summaries, categories and topic labels are generated automatically and
        will sometimes be wrong. They are a convenience, not a statement of fact,
        and should not be relied on where accuracy matters. You can correct any
        categorisation yourself.
      </p>

      <h2>Third-party platforms</h2>
      <p>
        Capturing through Telegram, Instagram or any other platform is also
        governed by that platform&apos;s terms. We do not control them, and access
        through them may change or stop without notice.
      </p>

      <h2>Availability</h2>
      <p>
        No uptime guarantee. The service may be unavailable, change, or be
        discontinued. Keep your own copy of anything you cannot afford to lose.
      </p>

      <h2>Liability</h2>
      <p>
        Provided without warranty of any kind. To the extent the law allows, we
        are not liable for data loss, inaccurate output, or damages arising from
        use of the service.
      </p>

      <h2>Ending your use</h2>
      <p>
        You can delete your account at any time — see{" "}
        <Link href="/data-deletion">Data Deletion</Link>. We may suspend accounts
        that breach these terms.
      </p>

      <h2>Contact</h2>
      <p>
        <a href="mailto:harshvardhanbagri904@gmail.com">
          harshvardhanbagri904@gmail.com
        </a>
      </p>
    </main>
  );
}
