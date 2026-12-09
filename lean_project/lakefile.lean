-- lakefile.lean
import Lake
open Lake DSL

package «oracle» where
  leanOptions := #[⟨`autoImplicit, false⟩]

-- Mathlib ÉPINGLÉ sur un tag de release (jamais master) : sinon le hook
-- post-update de master écrase lean-toolchain avec une version rc et la
-- reproductibilité saute. Le tag doit correspondre à lean-toolchain.
require mathlib from git
  "https://github.com/leanprover-community/mathlib4.git" @ "v4.30.0"

-- Option : réutiliser les formalisations déjà vérifiées plutôt que re-formaliser.
-- require formalConjectures from git
--   "https://github.com/google-deepmind/formal-conjectures.git"

@[default_target]
lean_lib «ErdosLean» where
  -- Pas de module racine ErdosLean.lean : on construit TOUS les sous-modules
  -- du dossier ErdosLean/ (Imports, Verified, Attempts/*). Sans ce glob, Lake
  -- cherche le module racine absent → « some modules have bad imports ».
  globs := #[.submodules `ErdosLean]
