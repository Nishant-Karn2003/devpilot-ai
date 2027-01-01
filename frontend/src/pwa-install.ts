export interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform: string }>;
}

let deferredPrompt: BeforeInstallPromptEvent | null = null;
const listeners = new Set<(available: boolean) => void>();

function isBeforeInstallPromptEvent(event: Event): event is BeforeInstallPromptEvent {
  return typeof (event as Event & { prompt?: unknown }).prompt === 'function' && 'userChoice' in event;
}

function notifyListeners() {
  listeners.forEach(listener => listener(deferredPrompt !== null));
}

if (typeof window !== 'undefined') {
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    if (!isBeforeInstallPromptEvent(event)) return;
    deferredPrompt = event;
    notifyListeners();
  });
}

export function hasInstallPrompt() {
  return deferredPrompt !== null;
}

export function subscribeToInstallPrompt(listener: (available: boolean) => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export async function promptInstall(): Promise<'accepted' | 'dismissed' | null> {
  if (!deferredPrompt) return null;
  const prompt = deferredPrompt;
  await prompt.prompt();
  const { outcome } = await prompt.userChoice;
  deferredPrompt = null;
  notifyListeners();
  return outcome;
}

export function getInstallInstructions(userAgent = typeof navigator === 'undefined' ? '' : navigator.userAgent) {
  if (/iphone|ipad|ipod/i.test(userAgent)) {
    return 'On iPhone or iPad, tap Share in Safari, then choose Add to Home Screen.';
  }
  if (/android/i.test(userAgent)) {
    return 'On Android, open your browser menu (⋮) and choose Install app or Add to Home screen.';
  }
  return 'Open your browser menu or address-bar install icon and choose Install app.';
}
