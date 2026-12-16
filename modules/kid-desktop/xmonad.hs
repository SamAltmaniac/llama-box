-- XMonad for kidbook: llama-box's LaserWave XMonad, made child-proof.
--
-- * One app fills the screen at a time; the dock (xmobar, bottom) switches
--   apps by clicking; a slim top bar has the clock, volume and brightness.
--   No workspaces, borders or tiling to get lost in.
-- * The default XMonad keys and mouse bindings are all replaced: random
--   key presses do nothing except the volume/brightness keys.
-- * Grown-ups: hold Super(Cmd)+Ctrl+Alt and press
--     Return  terminal      c  close window      q  restart XMonad
--
-- NixOS compiles this (services.xserver.windowManager.xmonad.config).
-- Edit it in the repo, rebuild, then Cmd+Ctrl+Alt+q.

import Data.Char (toLower)
import Data.List (isInfixOf)
import qualified Data.Map as M
import XMonad
import XMonad.Hooks.EwmhDesktops (ewmh)
import XMonad.Hooks.ManageDocks (avoidStruts, docks)
import XMonad.Hooks.ManageHelpers (doCenterFloat, doFullFloat, isDialog)
import XMonad.Hooks.StatusBar (statusBarProp, statusBarPropTo, withSB)
import XMonad.Layout.NoBorders (noBorders)
import XMonad.Util.EZConfig (mkKeymap)
import XMonad.Util.SpawnOnce (spawnOnce)

------------------------------------------------------------------------
-- LaserWave palette (github.com/Jaredk3nt/laserwave)

bg :: String
bg = "#27212e"

------------------------------------------------------------------------

main :: IO ()
main =
  xmonad
    . ewmh -- lets the dock raise an app that is already open (wmctrl -a)
    -- Three xmobars: the two dock rows (bottom) and the slim top bar.
    . withSB
      ( statusBarProp "xmobar" (pure def)
          <> statusBarPropTo "_XMONAD_LOG_DOCK2" "xmobar ~/.config/xmobar/dock2" (pure def)
          <> statusBarPropTo "_XMONAD_LOG_TOP" "xmobar ~/.config/xmobar/topbar" (pure def)
      )
    . docks
    $ myConfig

myConfig =
  def
    { modMask = mod4Mask -- Cmd key
    , terminal = "kid-terminal"
    , borderWidth = 0
    , workspaces = ["home"]
    , layoutHook = avoidStruts (noBorders Full)
    , manageHook = myManageHook
    , startupHook = myStartupHook
    , keys = \c -> mkKeymap c myKeys
    , mouseBindings = const M.empty -- no Cmd+drag floating windows away
    , focusFollowsMouse = False
    , clickJustFocuses = True
    }

-- Only these keys do anything. kid-volume / kid-brightness are the same
-- commands the dock buttons run (modules/kid-desktop/default.nix).
myKeys :: [(String, X ())]
myKeys =
  [ ("<XF86AudioRaiseVolume>", spawn "kid-volume up")
  , ("<XF86AudioLowerVolume>", spawn "kid-volume down")
  , ("<XF86AudioMute>", spawn "kid-volume mute")
  , ("<XF86MonBrightnessUp>", spawn "kid-brightness up")
  , ("<XF86MonBrightnessDown>", spawn "kid-brightness down")
  , ("<XF86KbdBrightnessUp>", spawn "kid-brightness kbd-up")
  , ("<XF86KbdBrightnessDown>", spawn "kid-brightness kbd-down")
  , -- Grown-ups only.
    ("M-C-M1-<Return>", spawn "kid-terminal")
  , ("M-C-M1-c", kill)
  , ("M-C-M1-q", restart "xmonad" True)
  ]

-- Case-insensitive match on the window class.
classHas :: String -> Query Bool
classHas s = (s `isInfixOf`) . map toLower <$> className

myManageHook :: ManageHook
myManageHook =
  composeAll
    [ isDialog --> doCenterFloat
    , -- Tux Paint draws at a fixed size; give it the whole screen. Its own
      -- Quit button brings the dock back.
      classHas "tuxpaint" --> doFullFloat
    ]

myStartupHook :: X ()
myStartupHook = do
  spawnOnce ("xsetroot -cursor_name left_ptr -solid '" ++ bg ++ "'")
  -- Open the tutor straight away.
  spawnOnce "kid-open tutor"
