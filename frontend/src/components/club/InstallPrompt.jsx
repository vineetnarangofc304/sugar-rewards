import React, { useEffect, useState } from "react";
import { Share, X, Smartphone } from "lucide-react";

const KEY = "club_install_dismissed";
const standalone = () => window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone;
const ios = () => /iphone|ipad|ipod/i.test(navigator.userAgent);

export const InstallPrompt = () => {
  const [evt, setEvt] = useState(null);
  const [show, setShow] = useState(false);
  const [help, setHelp] = useState(false);

  useEffect(() => {
    if (standalone() || localStorage.getItem(KEY)) return;
    const onPrompt = (e) => { e.preventDefault(); setEvt(e); };
    window.addEventListener("beforeinstallprompt", onPrompt);
    const t = setTimeout(() => setShow(true), 2500);
    return () => { window.removeEventListener("beforeinstallprompt", onPrompt); clearTimeout(t); };
  }, []);

  const close = () => { localStorage.setItem(KEY, "1"); setShow(false); };
  const add = async () => {
    if (!evt) return setHelp(true);
    evt.prompt();
    const r = await evt.userChoice;
    if (r.outcome === "accepted") close();
  };
  if (!show) return null;

  return (
    <div data-testid="club-install-prompt" className="mx-3 sm:mx-[8%] mt-2 rounded-xl bg-[#111b21] text-white px-3.5 py-3 shadow-lg club-pop">
      <div className="flex items-start gap-3">
        <img src="/club-icon-192.png" alt="" className="w-10 h-10 rounded-xl shrink-0" />
        <div className="flex-1 min-w-0">
          <div className="text-[14px] font-semibold">Add Beauty Club to your home screen</div>
          {!help ? <div className="text-[12.5px] text-white/70">Open your points and rewards in one tap, like an app.</div>
            : ios() ? <div data-testid="club-install-ios-help" className="text-[12.5px] text-white/80">Tap <Share size={13} className="inline -mt-0.5" /> Share at the bottom of Safari, then <b>Add to Home Screen</b>.</div>
              : <div data-testid="club-install-help" className="text-[12.5px] text-white/80">Tap the browser menu <b>⋮</b>, then <b>Add to Home screen</b> or <b>Install app</b>.</div>}
        </div>
        <button data-testid="club-install-dismiss" onClick={close} aria-label="Close" className="text-white/60 hover:text-white"><X size={18} /></button>
      </div>
      {!help && (
        <div className="flex justify-end gap-2 mt-2">
          <button data-testid="club-install-later" onClick={close} className="px-3 h-8 rounded-full text-[13px] text-white/70 hover:text-white">Not now</button>
          <button data-testid="club-install-add" onClick={add} className="px-3.5 h-8 rounded-full bg-[#00a884] text-[13px] font-semibold flex items-center gap-1.5 active:scale-95 transition-transform"><Smartphone size={14} /> Add</button>
        </div>
      )}
    </div>
  );
};
