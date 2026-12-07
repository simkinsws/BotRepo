/* Keyboard Mapping prototype: the isolated model (spec section 12). Mock data only; nothing here is read or written by
   the engine, the input executor or production persistence. */

export type KeyboardCategory = "movement" | "combat" | "potions" | "skills" | "app-control";

export type BindingStatus = "assigned" | "unassigned" | "conflict" | "reserved" | "unsupported";

export type TabId = "keyboard" | "bindings" | "profiles" | "import";

/** A physical key of the 104-key ANSI layout. `id` is the KeyboardEvent.code value, so it never depends on the
    displayed character (left / right modifiers, numpad digits and Numpad Enter have their own ids). */
export interface KeyDef {
  id: string;
  label: string;
  /** a second, smaller legend line (e.g. "SysRq" under "PrtSc") */
  sub?: string;
  /** the text in key pills and lists ("L Shift", "Num 7") */
  display: string;
  /** the full name for tooltips and screen readers ("Left Shift", "Numpad 7") */
  name: string;
  section: KeySection;
  /** position and size in keyboard units (x, w) and rows (y, h) inside the section */
  x: number;
  y: number;
  w: number;
  h: number;
}

export type KeySection = "main" | "nav" | "numpad";

export interface ActionDef {
  id: string;
  label: string;
  /** short form for narrow places (compact cards, key tooltips stay full) */
  short?: string;
  description: string;
  category: KeyboardCategory;
  iconId: string;
  supported: boolean;
  editable: boolean;
}

export interface KeyboardBindingDraft {
  actionId: string;
  label: string;
  category: KeyboardCategory;
  keyCode: string | null;
  displayKey: string | null;
  iconId: string | null;
  supported: boolean;
  editable: boolean;
}

export interface KeyboardProfileDraft {
  id: string;
  name: string;
  description: string;
  tags: string[];
  bindings: KeyboardBindingDraft[];
  readOnly: boolean;
}

/* Import / Scan (spec section 10): demonstration results only, never a recognition result. */
export type ReviewStatus = "unreviewed" | "confirmed" | "unknown" | "empty";

export interface DetectedItem {
  /** the hotbar slot index shown in the source image, 0..9 (display only; never proves a key) */
  slot: number;
  /** the proposed classification: a catalog action id, or null when unknown */
  actionId: string | null;
  label: string;
  /** the proposed key (KeyboardEvent.code), or null when none was supplied */
  keyCode: string | null;
  iconId: string | null;
  review: ReviewStatus;
  include: boolean;
  /** true while the entry is an unmodified demonstration fixture */
  demo: boolean;
}

export type SuggestionState =
  | "ok"            // applicable
  | "unchanged"     // the draft already has this key for this action
  | "review"        // not confirmed by the user yet
  | "unknown"       // no classification
  | "unsupported"   // the classification is not a supported, editable action
  | "no-key"        // no proposed key
  | "invalid-key"   // the proposed key is not part of the layout
  | "reserved"      // a reserved key (F12)
  | "conflict"      // the key is used by another action in the proposed draft
  | "empty";        // an empty slot

export interface Suggestion {
  item: DetectedItem;
  state: SuggestionState;
  /** the draft's current key for the classified action */
  currentKey: string | null;
  /** names of the other actions that share the proposed key */
  conflictsWith: string[];
}

export interface Toast {
  id: number;
  kind: "success" | "warning" | "error" | "info";
  text: string;
}

export interface KeyboardModuleState {
  activeTab: TabId;
  selectedProfileId: string | null;
  activeProfileId: string | null;
  selectedKeyCode: string | null;
  selectedActionId: string | null;
  isEditMode: boolean;
  isSidebarCollapsed: boolean;
  savedProfiles: KeyboardProfileDraft[];
  draftProfile: KeyboardProfileDraft | null;
  detected: DetectedItem[];
  /** the profile the user asked to switch to while the draft had unsaved changes */
  pendingProfileId: string | null;
  toasts: Toast[];
  /** a counter for toast and new-profile ids (deterministic, no clock) */
  seq: number;
}
