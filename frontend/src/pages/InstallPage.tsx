/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import PageContainer from '@/components/layout/PageContainer'

const docs = 'https://github.com/library30/l30/blob/main'

export default function InstallPage() {
  return (
    <div className="min-h-screen bg-lsc-white dark:bg-earth-900">
      <PageContainer className="py-12">
        <div className="max-w-3xl space-y-8">
          <header className="space-y-3">
            <h1 className="text-3xl font-bold text-earth-900 dark:text-earth-50">Install L30</h1>
            <p>Use a dedicated Docker host with at least 2 CPUs, 4 GB of RAM and port 8081 free.
              Start with Git and Python 3. Keep this installation private while you create the administrator account.</p>
          </header>
          <section className="space-y-3">
            <h2 className="text-xl font-semibold">Start a new library</h2>
            <p>On a fresh Ubuntu server, run these commands as root in a trusted directory. The installer sets up Docker and asks for your library details and a public backup key.
              Keep the generated <code>.env</code> file private.</p>
            <pre tabIndex={0} className="overflow-x-auto rounded-lg bg-earth-900 p-4 text-sm text-earth-50">
              <code>{`git clone https://github.com/library30/l30.git my-library
cd my-library
./install.py --install-deps`}</code>
            </pre>
            <p>Already have the prerequisites? Run <code>./install.py</code>. For a private trial with
              fictional records and no backups, run <code>./install.py --trial</code>.</p>
            <details>
              <summary className="cursor-pointer underline">Manual setup with Docker Compose</summary>
              <pre tabIndex={0} className="overflow-x-auto rounded-lg bg-earth-900 p-4 text-sm text-earth-50">
                <code>{`./setup.sh
docker compose -f docker-compose.dist.yml up -d --build
docker compose -f docker-compose.dist.yml ps`}</code>
              </pre>
            </details>
            <p>Once the services are healthy, open <code>http://localhost:8081</code> on the host.
              Choose <strong>Set Up My Library</strong> to create your administrator account.</p>
          </section>
          <section className="space-y-3">
            <h2 className="text-xl font-semibold">Before opening to the public</h2>
            <p>Keep first-time setup private. For a remote server, connect through an SSH tunnel.
              Follow the <a className="underline" href={`${docs}/INSTALL.md`}>server installation guide</a> to
              configure your domain and HTTPS.</p>
          </section>
          <section className="space-y-3">
            <h2 className="text-xl font-semibold">Backups and updates</h2>
            <p>The guided library installation schedules encrypted database backups. Test a restore before importing patron records.
              Keep a separate secure copy of uploads and encryption keys.</p>
            <p>Before upgrading, read the release notes and check the migration steps in the{' '}
              <a className="underline" href={`${docs}/SELF_HOSTING.md`}>self-hosting guide</a>.</p>
          </section>
        </div>
      </PageContainer>
    </div>
  )
}
