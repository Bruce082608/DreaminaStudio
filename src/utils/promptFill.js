import { createContext } from 'react';

// Passed through context so the markdown components of AgentMarkdown keep a stable identity;
// rebuilding them on every workspace render would remount each prompt block.
export const PromptFillContext = createContext({ canFill: false, onFill: () => false });
