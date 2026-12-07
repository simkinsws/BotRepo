/* The prototype's action catalog (demonstration entries; spec 7.7 and 10.5). An action here is a label in a mock
   configuration: nothing in this module sends a key, starts the bot or wires an action to the input executor. The
   emergency stop is not an action: F12 is reserved in the layout (keyboardLayout.RESERVED_KEYS). */
import type { ActionDef, KeyboardCategory } from "../keyboardMapping.types";

export interface CategoryDef {
  id: KeyboardCategory;
  title: string;
  /** the colour legend's word */
  legend: string;
  description: string;
}

export const CATEGORIES: readonly CategoryDef[] = [
  { id: "movement", title: "Movement", legend: "Movement", description: "Character movement and jumping." },
  { id: "combat", title: "Combat", legend: "Combat", description: "Attacks, secondary skills and loot." },
  { id: "potions", title: "Potions", legend: "Potions", description: "HP, MP and buff consumables." },
  { id: "skills", title: "Skills", legend: "Skills", description: "Assignable skill slots." },
  { id: "app-control", title: "App Controls", legend: "App Control", description: "Control the bot and its overlay." },
];
export const CATEGORY_BY_ID: ReadonlyMap<KeyboardCategory, CategoryDef> = new Map(CATEGORIES.map((c) => [c.id, c]));

const a = (id: string, category: KeyboardCategory, label: string, iconId: string, description: string,
  extra: Partial<ActionDef> = {}): ActionDef =>
  ({ id, category, label, iconId, description, supported: true, editable: true, ...extra });

export const ACTIONS: readonly ActionDef[] = [
  a("move.up", "movement", "Move Up", "arrow-up", "Move or climb up."),
  a("move.down", "movement", "Move Down", "arrow-down", "Move or climb down."),
  a("move.left", "movement", "Move Left", "arrow-left", "Walk to the left."),
  a("move.right", "movement", "Move Right", "arrow-right", "Walk to the right."),
  a("move.jump", "movement", "Jump", "jump", "Jump in place or while walking."),
  a("combat.attack", "combat", "Attack / Main Skill", "sword", "Primary attack or skill.", { short: "Attack / Main" }),
  a("combat.secondary", "combat", "Secondary Skill", "swords", "Secondary attack or skill.", { short: "Secondary" }),
  a("combat.loot", "combat", "Pick Up Loot", "hand", "Pick up items from the ground.", { short: "Loot" }),
  a("potion.hp", "potions", "HP Potion", "potion-red", "Restore HP."),
  a("potion.mp", "potions", "MP Potion", "potion-blue", "Restore MP."),
  a("potion.buff", "potions", "Buff Potion", "potion-gold", "A temporary buff."),
  a("potion.elixir", "potions", "Elixir", "potion-purple", "Restore HP and MP."),
  a("skill.1", "skills", "Skill Slot 1", "skill-burst", "Assignable skill slot."),
  a("skill.2", "skills", "Skill Slot 2", "skill-flame", "Assignable skill slot."),
  a("skill.3", "skills", "Skill Slot 3", "skill-swirl", "Assignable skill slot."),
  a("skill.4", "skills", "Skill Slot 4", "skill-ice", "Assignable skill slot."),
  a("app.startStop", "app-control", "Start / Stop Bot", "play", "Start or stop the bot (prototype label only).", { short: "Start / Stop" }),
  a("app.pause", "app-control", "Pause / Resume", "pause", "Pause or resume (prototype label only).", { short: "Pause" }),
  a("app.settings", "app-control", "Open Settings", "settings", "Open the settings page (prototype label only).", { short: "Settings" }),
  a("app.overlay", "app-control", "Show / Hide Overlay", "monitor", "Toggle the overlay (prototype label only).", { short: "Overlay" }),
];

export const ACTION_BY_ID: ReadonlyMap<string, ActionDef> = new Map(ACTIONS.map((x) => [x.id, x]));

/** Actions a valid configuration must assign (spec 9.6 "missing required assignments"). */
export const REQUIRED_ACTIONS: readonly string[] = ["move.left", "move.right", "move.jump", "combat.attack"];

export const actionsIn = (category: KeyboardCategory): ActionDef[] => ACTIONS.filter((x) => x.category === category);
