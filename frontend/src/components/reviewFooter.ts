import { createContext } from "react";

/** Place in the footer of the review dialog where the open section puts its own actions. */
export const ReviewFooter = createContext<HTMLElement | null>(null);
