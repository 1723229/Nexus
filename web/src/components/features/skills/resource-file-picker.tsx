import { FolderOpen, Upload } from "lucide-react";
import styles from "./resource-form.module.css";

export function ResourceFilePicker({
  label,
  directory = false,
  clearAfterPick = false,
  onPick,
  ...inputProps
}: Omit<React.ComponentProps<"input">, "type" | "onChange"> & {
  label: string;
  directory?: boolean;
  clearAfterPick?: boolean;
  onPick: (files: FileList | null) => void;
}) {
  const Icon = directory ? FolderOpen : Upload;
  return (
    <label className={styles.filePicker}>
      <input
        {...inputProps}
        type="file"
        className="sr-only"
        {...(directory ? { webkitdirectory: "" } : {})}
        onChange={(event) => {
          onPick(event.currentTarget.files);
          // Allow selecting the same file again after removing it from the draft.
          if (clearAfterPick) {
            // eslint-disable-next-line no-param-reassign
            event.currentTarget.value = "";
          }
        }}
      />
      <span className={styles.fileButton}>
        <Icon size={15} aria-hidden />
        {label}
      </span>
    </label>
  );
}
