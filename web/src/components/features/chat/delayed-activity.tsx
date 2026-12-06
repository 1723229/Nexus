import { useEffect, useState } from "react";
import { MatrixLoader } from "#/components/shared/MatrixLoader";

/** Only mount while there is genuinely outstanding work. Fast replies skip this line. */
export function DelayedActivity({
  label,
  testId,
}: {
  label: string;
  testId?: string;
}) {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const timeout = window.setTimeout(() => setVisible(true), 800);
    return () => window.clearTimeout(timeout);
  }, []);
  return visible ? (
    <div
      role="status"
      aria-busy="true"
      data-testid={testId}
      className="flex items-center gap-2 py-1 text-sm text-muted"
    >
      <MatrixLoader size={15} />
      {label}
    </div>
  ) : null;
}
