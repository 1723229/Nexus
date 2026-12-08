import styles from "#/components/features/chat/composer.module.css";
import { NewChat } from "#/components/features/home/new-chat";
import { LlmNotConfiguredBanner } from "#/components/features/home/llm-not-configured-banner";
import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";

function HomeScreen() {
  const projectId = useConversationProjectFilter((state) => state.projectId);
  return (
    <div
      data-testid="home-screen"
      className={`${styles.homeScreen} custom-scrollbar-always h-full overflow-y-auto rounded-xl px-4 md:px-0 lg:px-10.5`}
    >
      <div className="md:px-4 lg:px-0">
        <LlmNotConfiguredBanner />
      </div>
      <NewChat key={projectId ?? "none"} />
    </div>
  );
}

export default HomeScreen;
