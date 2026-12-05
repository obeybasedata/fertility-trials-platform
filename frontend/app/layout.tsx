import type { ReactNode } from 'react';
export const metadata = { title: 'Fertility Trials Intelligence', description: 'Drug-based fertility clinical trial registry dashboard' };
export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body style={{margin:0,fontFamily:'Inter,system-ui,sans-serif',background:'#f5f7fb',color:'#172033'}}>{children}</body></html>;
}
