-- XMonad config for llama-box: LaserWave colours, Ghostty, Rofi, Xmobar.
-- NixOS compiles this (services.xserver.windowManager.xmonad.config), so
-- there is no ~/.xmonad. Edit it in the repo, run `nixos-rebuild switch`,
-- then press Super+q to restart into the new binary.

import XMonad
import XMonad.Hooks.EwmhDesktops (ewmh, ewmhFullscreen)
import XMonad.Hooks.ManageHelpers (doCenterFloat, isDialog)
import XMonad.Hooks.StatusBar (defToggleStrutsKey, statusBarProp, withEasySB)
import XMonad.Hooks.StatusBar.PP
import XMonad.Layout.NoBorders (smartBorders)
import XMonad.Layout.Renamed (Rename (Replace), renamed)
import XMonad.Layout.Spacing (spacingWithEdge)
import qualified XMonad.StackSet as W
import XMonad.Util.EZConfig (additionalKeysP)
import XMonad.Util.SpawnOnce (spawnOnce)

------------------------------------------------------------------------
-- LaserWave palette (github.com/Jaredk3nt/laserwave)

bg, bgAlt, fg, gray, pink, blue, mint, purple, yellow :: String
bg     = "#27212e"
bgAlt  = "#3e3549"
fg     = "#ffffff"
gray   = "#91889b"
pink   = "#eb64b9"
blue   = "#40b4c4"
mint   = "#74dfc4"
purple = "#b381c5"
yellow = "#ffe261"

------------------------------------------------------------------------

main :: IO ()
main =
  getDirectories
    >>= launch
      ( ewmhFullscreen
          . ewmh
          . withEasySB (statusBarProp "xmobar" (pure myXmobarPP)) defToggleStrutsKey
          $ myConfig
      )

myConfig =
  def
    { modMask = mod4Mask -- Super / Windows key
    , terminal = "ghostty"
    , borderWidth = 2
    , normalBorderColor = bgAlt
    , focusedBorderColor = pink
    , workspaces = map show [1 .. 9 :: Int]
    , layoutHook = myLayout
    , manageHook = myManageHook <+> manageHook def
    , startupHook = myStartupHook
    }
    `additionalKeysP` myKeys

-- Added on top of the xmonad defaults:
--   Super+j/k focus, Super+Shift+j/k swap, Super+Space next layout,
--   Super+h/l resize master, Super+t re-tile a floating window,
--   Super+1..9 workspace, Super+Shift+1..9 move window there,
--   Super+Shift+c close window, Super+Shift+q quit, Super+b toggle the bar.
myKeys :: [(String, X ())]
myKeys =
  [ ("M-<Return>", spawn "ghostty")
  , ("M-S-<Return>", windows W.swapMaster)
  , ("M-p", spawn "rofi -show drun")
  , ("M-S-p", spawn "rofi -show run")
  , ("M-<Tab>", spawn "rofi -show window")
  , ("M-f", spawn "firefox")
  , -- NixOS builds the config; restart into whatever xmonad is now in PATH.
    ("M-q", restart "xmonad" True)
  ]

myLayout = smartBorders (tiled ||| wide ||| Full)
 where
  tiled = renamed [Replace "Tall"] $ spacingWithEdge 6 $ Tall 1 (3 / 100) (1 / 2)
  wide = renamed [Replace "Wide"] $ spacingWithEdge 6 $ Mirror (Tall 1 (3 / 100) (1 / 2))

myManageHook :: ManageHook
myManageHook =
  composeAll
    [ isDialog --> doCenterFloat
    , title =? "Picture-in-Picture" --> doFloat
    , className =? "Pavucontrol" --> doCenterFloat
    ]

myStartupHook :: X ()
myStartupHook = do
  spawnOnce ("xsetroot -cursor_name left_ptr -solid '" ++ bg ++ "'")

myXmobarPP :: PP
myXmobarPP =
  def
    { ppSep = xmobarColor bgAlt "" "  │  "
    , ppWsSep = ""
    , ppCurrent = xmobarColor bg pink . pad
    , ppVisible = xmobarColor blue "" . pad
    , ppHidden = xmobarColor fg "" . pad
    , ppHiddenNoWindows = xmobarColor gray "" . pad
    , ppUrgent = xmobarColor bg yellow . pad
    , ppLayout = xmobarColor purple ""
    , ppTitle = xmobarColor mint "" . shorten 70
    }
