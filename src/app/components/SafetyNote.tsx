/** Always-visible footer note. Numbers match the backend's crisis reply (backend/guardrails.py). */
export default function SafetyNote() {
  return (
    <p className="text-sm text-muted">
      Serenity AI is not a replacement for professional care. In the US, call or text{' '}
      <a href="tel:988" className="text-ink underline underline-offset-4 hover:text-ink-hi">
        988
      </a>{' '}
      for crisis support, or call{' '}
      <a href="tel:911" className="text-ink underline underline-offset-4 hover:text-ink-hi">
        911
      </a>{' '}
      in an emergency.
    </p>
  );
}
