export const PROJECTS_PATH = "/projects";

/** The Projects page with the New project dialog open. */
export const NEW_PROJECT_PATH = `${PROJECTS_PATH}?new=1`;

/** A project's page. */
export const projectPath = (projectId: number) =>
  `${PROJECTS_PATH}/${projectId}`;
