/* The product's DISPLAY name (owner, 2026-12-14: VORQETIX replaces "MS Farm Bot" in the visible branding; provisional,
   trademark clearance pending). The one React constant for it; Python has msbot/branding.py, the installer its
   AppDisplayName define. The logo stays the ProductMark component (components/ui/product-mark.tsx) until the owner
   supplies a new one.
   Display text only: the process / EXE name the Task Manager texts name (MSFarmBot) and every other identifier keep the
   former name. screens/update/model.ts has no imports (the node tests load it directly), so it repeats the name in its
   own APP_NAME; webui/tests/branding.test.ts pins the two equal. */
export const PRODUCT_NAME = "VORQETIX";
