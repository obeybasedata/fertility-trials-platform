import type { ReactNode } from 'react';
import './globals.css';

export const metadata = {
  title: 'Fertility Trials Intelligence',
  description: 'Drug-based fertility clinical trial registry dashboard',
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
