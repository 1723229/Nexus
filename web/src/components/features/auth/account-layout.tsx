import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import NexusMark from "#/assets/branding/nexus-logo.svg?react";
import { I18nKey } from "#/i18n/declaration";
import { buildAppPath } from "#/utils/base-path";

export function AccountLayout({
  children,
  testId,
}: {
  children: ReactNode;
  testId?: string;
}) {
  const { t } = useTranslation("nexus");
  return (
    <main
      data-testid={testId}
      className="login-layout bg-canvas-base text-contrast"
    >
      <section className="login-column">
        <div className="login-wordmark">
          <NexusMark width={28} height={28} />
          {t(I18nKey.BRANDING$NEXUS)}
        </div>
        {children}
      </section>
      <div className="login-art" aria-hidden="true">
        <img
          src={buildAppPath("/onboarding/nexus-project-lifecycle.webp")}
          alt=""
          width={1254}
          height={1254}
          decoding="async"
        />
      </div>
    </main>
  );
}
