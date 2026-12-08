export function SafetyFooter({ text }: { text?: string }) {
  return (
    <footer className="safety">
      {text ?? "Not validated. Not for safety decisions or EN 13445 compliance."} Total damage is a
      linear sum of fatigue and creep: an MVP approximation.
    </footer>
  );
}
