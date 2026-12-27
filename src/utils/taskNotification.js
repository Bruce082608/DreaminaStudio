import { createContext } from 'react';

// A one-shot selection survives the route change from credits/profile without
// persisting an account's task IDs in the URL or browser storage.
export const TaskNotificationContext = createContext([]);
