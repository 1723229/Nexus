import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import CheckCircleIcon from "#/icons/u-check-circle.svg?react";
import { TaskItem } from "#/components/conversation-events/chat/task-tracking/task-item";
import { useTaskList } from "#/hooks/use-task-list";
import { cn } from "#/utils/utils";
import { ConversationTabEmptyState } from "#/components/features/conversation/conversation-tab-empty-state";

function TaskListTab() {
  const { t } = useTranslation("nexus");
  const { taskList } = useTaskList();

  if (taskList.length === 0) {
    return (
      <ConversationTabEmptyState icon={<CheckCircleIcon />}>
        {t(I18nKey.COMMON$NO_TASKS)}
      </ConversationTabEmptyState>
    );
  }

  const completed = taskList.filter((task) => task.status === "done").length;
  return (
    <main className="flex h-full min-w-0 flex-col gap-3 overflow-y-auto p-4 custom-scrollbar-always">
      <header className="flex items-center justify-between text-sm font-semibold">
        <h2>{t(I18nKey.COMMON$TASKS)}</h2>
        <span className="text-xs tabular-nums text-muted">
          {completed} / {taskList.length}
        </span>
      </header>
      <progress
        aria-label={t(I18nKey.COMMON$TASKS)}
        className="h-1 w-full shrink-0 overflow-hidden rounded-full border-0 bg-surface-raised accent-contrast [&::-webkit-progress-bar]:bg-surface-raised [&::-webkit-progress-value]:bg-contrast"
        value={completed}
        max={taskList.length}
      />
      <ol className="grid gap-1">
        {taskList.map((task) => (
          <li
            key={task.id}
            data-active={task.status === "in_progress" ? "true" : "false"}
            className={cn(
              "min-w-0 rounded-lg",
              task.status === "in_progress" && "bg-surface-raised",
            )}
          >
            <TaskItem task={task} />
          </li>
        ))}
      </ol>
    </main>
  );
}

export default TaskListTab;
