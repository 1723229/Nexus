import { useEffect, useState } from "react";
import { MatrixLoader } from "#/components/shared/MatrixLoader";

interface ActivityProps {
  label: string;
  testId?: string;
}

export function ActivityIndicator({ label, testId }: ActivityProps) {
  return (
    <div
      role="status"
      aria-busy="true"
      data-testid={testId}
      className="flex items-center gap-2 py-1 text-sm text-muted"
    >
      <MatrixLoader size={15} />
      {label}
    </div>
  );
}

/** Brief gaps between tool steps can use the existing activity row. */
export function DelayedActivity(props: ActivityProps) {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const timeout = window.setTimeout(() => setVisible(true), 800);
    return () => window.clearTimeout(timeout);
  }, []);
  return visible ? <ActivityIndicator {...props} /> : null;
}
