.pragma library

function preferenceIcon(state) {
  if (state === "install") return "\u{F0403}"
  if (state === "remove") return "\u{F0404}"
  if (state === "skip") return "\u{F04AD}"
  return ""
}

function icons(rtl) {
  return {
  check:"\u{F0957}", pull:"\u{F01DA}", push:"\u{F0552}", publish:"\u{F0552}",
  previous:rtl ? "\u{F0054}" : "\u{F004D}", next:rtl ? "\u{F004D}" : "\u{F0054}",
  commit:"\u{F0818}", compare:"\u{F1492}", restore:"\u{F006F}",
  back:rtl ? "\u{F0054}" : "\u{F004D}",
  edit:"\u{F0CB6}", "edit-gitignore":"\u{F0CB6}", diff:"\u{F08AA}", history:"\u{F02DA}",
  "untrack-ignore":"\u{F06D1}", stage:"\u{F0412}", unstage:"\u{F0410}", discard:"\u{F103C}",
  add:"\u{F0EED}", untrack:"\u{F1AA2}", ignore:"\u{F06D1}", unignore:"\u{F06D0}",
  "ignore-folder":"\u{F06D1}", "unignore-folder":"\u{F06D0}",
  create:"\u{F11DA}", install:"\u{F01DA}", remove:"\u{F0A7A}", repair:"\u{F0BE0}",
  keep:preferenceIcon("install"), save:preferenceIcon("install"), changeIcon:"\u{F11E3}", exclude:preferenceIcon("remove"), skip:preferenceIcon("skip"), skipGroup:preferenceIcon("skip"), forget:"\u{F073A}",
  plan:"\u{F06D0}", apply:"\u{F08A8}",
  use:"\u{F04CB}", setup:"\u{F14DF}", cancel:"\u{F0156}", confirm:"\u{F012C}"
  }
}
