import dotenv from 'dotenv';
import path from 'path';
import { prisma } from '../lib/prisma';
import { ClinicService } from '../services/clinicService';

dotenv.config({ path: path.resolve(__dirname, '../../../.env') });

async function main() {
  const [, , name, address, phone, inviteCode] = process.argv;
  if (!name || !address || !phone) {
    console.log('Usage: npm run clinic:create -- "<Hospital Name>" "<Address>" "<Phone>" [INVITE_CODE]');
    console.log('Example: npm run clinic:create -- "Sunrise Hospital" "45 MG Road, Jaipur" "+91 98290 11223" SUNRISE1');
    process.exit(1);
  }

  const res = await ClinicService.createClinic(
    { name, address, phone, inviteCode },
    'CLI_ONBOARDING'
  );

  console.log('\n✅ Clinic / Hospital Onboarded Successfully!');
  console.log(`• Clinic ID   : ${res.clinic.id}`);
  console.log(`• Name        : ${res.clinic.name}`);
  console.log(`• Invite Code : /link ${res.inviteCode}`);
  console.log(`• Telegram Deep-Link Payload: ${res.deepLinkCommand}\n`);
}

main()
  .catch((err) => {
    console.error('❌ Failed to create clinic:', err.message || err);
    process.exit(1);
  })
  .finally(async () => {
    await prisma.$disconnect();
  });
