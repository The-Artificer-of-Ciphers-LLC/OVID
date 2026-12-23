export default function Footer() {
  return (
    <footer className="border-t border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-950">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-4 px-4 py-4 text-xs text-neutral-600 dark:text-neutral-400">
        <span>OVID — Open Video Disc Identification Database</span>
        <div className="flex flex-wrap items-center gap-4">
          <a
            href="https://github.com/The-Artificer-of-Ciphers-LLC/OVID"
            target="_blank"
            rel="noopener noreferrer"
            className="hover:text-blue-600 transition-colors"
          >
            GitHub
          </a>
          <a
            href="https://github.com/sponsors/trek-e"
            target="_blank"
            rel="noopener noreferrer"
            className="hover:text-blue-600 transition-colors"
          >
            Sponsor
          </a>
          <a
            href="https://the-artificer-of-ciphers-llc.github.io/OVID/"
            target="_blank"
            rel="noopener noreferrer"
            className="hover:text-blue-600 transition-colors"
          >
            Documentation
          </a>
          <a
            href="https://creativecommons.org/publicdomain/zero/1.0/"
            target="_blank"
            rel="noopener noreferrer"
            className="hover:text-blue-600 transition-colors"
          >
            Data License (CC0 1.0)
          </a>
          <a
            href="https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/LICENSE"
            target="_blank"
            rel="noopener noreferrer"
            className="hover:text-blue-600 transition-colors"
          >
            Source License (AGPL-3.0-or-later)
          </a>
        </div>
      </div>
    </footer>
  );
}
