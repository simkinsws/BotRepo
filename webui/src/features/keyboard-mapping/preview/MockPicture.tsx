/* PREVIEW ONLY: the picture frame's stand-in for the preview's mock pictures (its mock backend holds no picture): the
   board drawn small, with the review's results on its keys. preview/main.tsx provides it through
   dialogs/ImportDialog.PictureStandInContext; the app never imports this file, so none of it reaches the app's build
   (scripts/check-bundle.mjs). */
import type { PictureStandIn } from "../dialogs/ImportDialog";
import { KeyboardBoard } from "../components/KeyboardBoard";

export const MOCK_PICTURE: PictureStandIn = {
  note: "(mock picture)",
  render: (keys) => <KeyboardBoard variant="mini" keys={keys} sections={["main", "nav"]} label="Mock picture of the game's key settings window" />,
};
