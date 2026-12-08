import type { ReactNode } from 'react';
import './globals.css';
import { EditingProvider } from './lib/editing';

export const metadata = {
  title: 'Fertility Trials Intelligence',
  description: 'Drug-based fertility clinical trial registry dashboard',
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body><EditingProvider>{children}</EditingProvider></body></html>;
}
