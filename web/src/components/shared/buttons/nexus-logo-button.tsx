import { useTranslation } from "react-i18next";
import NexusLogo from "#/assets/branding/nexus-logo.svg?react";
import { NavigationLink } from "#/components/shared/navigation-link";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";

const DEFAULT_LOGO_SIZE = 34;

export type NexusLogoButtonProps = {
  className?: string;
  logoClassName?: string;
  logoWidth?: number;
  logoHeight?: number;
  showName?: boolean;
};

export function NexusLogoButton({
  className,
  logoClassName,
  logoWidth = DEFAULT_LOGO_SIZE,
  logoHeight = DEFAULT_LOGO_SIZE,
  showName = false,
}: NexusLogoButtonProps = {}) {
  const { t } = useTranslation("nexus");

  return (
    <NavigationLink
      to="/conversations"
      aria-label={t(I18nKey.BRANDING$NEXUS_LOGO)}
      className={cn(className)}
    >
      <NexusLogo
        width={logoWidth}
        height={logoHeight}
        className={cn("shrink-0 text-contrast", logoClassName)}
      />
      {showName && (
        <span className="text-lg font-semibold tracking-tight text-contrast">
          {t(I18nKey.BRANDING$NEXUS)}
        </span>
      )}
    </NavigationLink>
  );
}
