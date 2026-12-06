import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { TaskItem as TaskItemType } from "#/types/agent-server/core/base/common";
import CircleIcon from "#/icons/u-circle.svg?react";
import CheckCircleIcon from "#/icons/u-check-circle.svg?react";
import CheckCircleHalfIcon from "#/icons/u-check-circle-half.svg?react";
import { cn } from "#/utils/utils";
import { Typography } from "#/ui/typography";
import { I18nKey } from "#/i18n/declaration";

interface TaskItemProps {
  task: Pick<TaskItemType, "title" | "status"> & { notes?: string };
}

export function TaskItem({ task }: TaskItemProps) {
  const { t } = useTranslation("nexus");

  const icon = useMemo(() => {
    switch (task.status) {
      case "todo":
        return <CircleIcon className="w-4 h-4 text-contrast" />;
      case "in_progress":
        return <CheckCircleHalfIcon className="w-4 h-4 text-contrast" />;
      case "done":
        return <CheckCircleIcon className="w-4 h-4 text-muted" />;
      default:
        return <CircleIcon className="w-4 h-4 text-contrast" />;
    }
  }, [task.status]);

  const isDoneStatus = task.status === "done";

  return (
    <div
      className="flex min-w-0 items-start gap-3 px-3.5 py-2.5"
      aria-current={task.status === "in_progress" ? "step" : undefined}
      data-name="item"
    >
      <div className="mt-0.5 shrink-0">{icon}</div>
      <div className="flex min-w-0 flex-col items-start gap-1 wrap-anywhere whitespace-pre-wrap leading-5">
        <Typography.Text
          className={cn("text-xs text-contrast", isDoneStatus && "text-muted")}
        >
          {task.title}
        </Typography.Text>
        {task.notes && (
          <Typography.Text className="text-3xs text-muted">
            {t(I18nKey.TASK_TRACKING_OBSERVATION$TASK_NOTES)}: {task.notes}
          </Typography.Text>
        )}
      </div>
    </div>
  );
}
