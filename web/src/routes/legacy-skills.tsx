import { redirect } from "react-router";
import { EXTENSIONS_PATH } from "#/utils/extension-paths";

export const clientLoader = ({ request }: { request: Request }) =>
  redirect(EXTENSIONS_PATH + new URL(request.url).search);
