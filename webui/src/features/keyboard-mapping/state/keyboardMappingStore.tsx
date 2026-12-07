/* The module store: React's own useReducer + context (no second state library). One draft for all four tabs; every
   derived value is memoised from it here and never stored. */
import { createContext, useContext, useMemo, useReducer, type Dispatch, type ReactNode } from "react";
import type { KeyboardModuleState, KeyboardProfileDraft, Suggestion } from "../keyboardMapping.types";
import { type ModuleAction, dirty, initialState, reducer, savedOf } from "./keyboardMappingReducer";
import { type KeyState, keyStates } from "./keyboardMappingSelectors";
import {
  type Counts, type SaveCheck, type Validation, countBindings, evaluateSuggestions, saveCheck, validateProfile,
} from "./keyboardMappingValidation";

export interface Derived {
  draft: KeyboardProfileDraft;
  saved: KeyboardProfileDraft | undefined;
  keys: Map<string, KeyState>;
  counts: Counts;
  validation: Validation;
  dirty: boolean;
  save: SaveCheck;
  suggestions: Suggestion[];
  readOnly: boolean;
}

interface Ctx { state: KeyboardModuleState; dispatch: Dispatch<ModuleAction>; d: Derived }
const StoreCtx = createContext<Ctx | null>(null);

export function KeyboardMappingProvider({ initial, children }: { initial?: KeyboardModuleState; children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initial ?? null, (x) => x ?? initialState());
  const draft = state.draftProfile!;
  const saved = savedOf(state);
  const keys = useMemo(() => keyStates(draft.bindings), [draft.bindings]);
  const counts = useMemo(() => countBindings(draft.bindings), [draft.bindings]);
  const validation = useMemo(() => validateProfile(draft, state.savedProfiles), [draft, state.savedProfiles]);
  const suggestions = useMemo(() => evaluateSuggestions(state.detected, draft.bindings), [state.detected, draft.bindings]);
  const isDirty = dirty(state);
  const save = useMemo(() => saveCheck(draft, saved, state.savedProfiles), [draft, saved, state.savedProfiles]);
  const value = useMemo<Ctx>(() => ({ state, dispatch,
    d: { draft, saved, keys, counts, validation, dirty: isDirty, save, suggestions, readOnly: !!saved?.readOnly } }),
  [state, draft, saved, keys, counts, validation, isDirty, save, suggestions]);
  return <StoreCtx.Provider value={value}>{children}</StoreCtx.Provider>;
}

export function useKM(): Ctx {
  const c = useContext(StoreCtx);
  if (!c) throw new Error("useKM outside KeyboardMappingProvider");
  return c;
}
