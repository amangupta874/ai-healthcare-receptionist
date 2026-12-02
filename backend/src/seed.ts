import { PrismaClient, Role, KnowledgeType, KnowledgeStatus } from '@prisma/client';
import dotenv from 'dotenv';
import path from 'path';

dotenv.config({ path: path.resolve(__dirname, '../../.env') });

const prisma = new PrismaClient();

export const DEMO_CLINIC_ID = '11111111-1111-1111-1111-111111111111';

export async function seed() {
  console.log('🌱 Starting database seed...');

  // 1. Demo Clinic
  const clinic = await prisma.clinic.upsert({
    where: { id: DEMO_CLINIC_ID },
    update: {},
    create: {
      id: DEMO_CLINIC_ID,
      name: 'City Care Clinic',
      address: '123 Health Avenue, Civil Lines, Jaipur, Rajasthan 302006',
      phone: '+91 98765 43210',
      email: 'reception@citycareclinic.in',
      timezone: 'Asia/Kolkata',
      workingHours: {
        monday: { open: '09:00', close: '18:00' },
        tuesday: { open: '09:00', close: '18:00' },
        wednesday: { open: '09:00', close: '18:00' },
        thursday: { open: '09:00', close: '18:00' },
        friday: { open: '09:00', close: '18:00' },
        saturday: { open: '09:00', close: '18:00' },
        sunday: { closed: true }
      },
      isActive: true
    }
  });
  console.log(`✅ Clinic created/verified: ${clinic.name} (${clinic.id})`);

  // 2. Demo Doctors
  const doctorsData = [
    {
      id: '22222222-2222-2222-2222-222222222222',
      name: 'Dr. Priya Sharma',
      specialty: 'Cardiology',
      consultationFee: 600
    },
    {
      id: '33333333-3333-3333-3333-333333333333',
      name: 'Dr. Rajesh Verma',
      specialty: 'General Physician',
      consultationFee: 400
    },
    {
      id: '44444444-4444-4444-4444-444444444444',
      name: 'Dr. Neha Patel',
      specialty: 'Dentistry',
      consultationFee: 500
    }
  ];

  for (const doc of doctorsData) {
    const doctor = await prisma.doctor.upsert({
      where: { id: doc.id },
      update: {
        name: doc.name,
        specialty: doc.specialty,
        consultationFee: doc.consultationFee
      },
      create: {
        id: doc.id,
        clinicId: clinic.id,
        name: doc.name,
        specialty: doc.specialty,
        consultationFee: doc.consultationFee,
        isActive: true
      }
    });

    // Seed Schedules: Monday to Saturday (1 to 6)
    for (let weekday = 1; weekday <= 6; weekday++) {
      const scheduleId = `sched-${doc.id}-${weekday}`;
      const existingSchedule = await prisma.schedule.findFirst({
        where: { doctorId: doctor.id, weekday }
      });

      if (!existingSchedule) {
        await prisma.schedule.create({
          data: {
            id: scheduleId,
            doctorId: doctor.id,
            weekday,
            startTime: '09:00',
            endTime: '17:00',
            slotMinutes: 30
          }
        });
      }
    }
  }
  console.log(`✅ ${doctorsData.length} Doctors and schedules created/verified.`);

  // 3. Approved Knowledge Items
  const knowledgeData = [
    {
      type: KnowledgeType.TIMING,
      question: 'What are the clinic timings?',
      content: 'City Care Clinic is open Monday to Saturday from 09:00 AM to 06:00 PM. The clinic is closed on Sundays.'
    },
    {
      type: KnowledgeType.FEE,
      question: 'What are the consultation fees?',
      content: 'General Physician consultation fee is ₹400. Cardiology consultation is ₹600. Dentistry checkup is ₹500. Free follow-up consultation is provided within 7 days of your first visit.'
    },
    {
      type: KnowledgeType.POLICY,
      question: 'Is parking available at the clinic?',
      content: 'Yes, ample dedicated parking space for both two-wheelers and four-wheelers is available directly in front of the clinic premises free of charge.'
    },
    {
      type: KnowledgeType.POLICY,
      question: 'Do you accept health insurance for cashless treatment?',
      content: 'Yes, City Care Clinic supports cashless insurance claims for Star Health, Care Health, HDFC ERGO, and ICICI Lombard.'
    },
    {
      type: KnowledgeType.FAQ,
      question: 'Do I need an appointment or can I walk in?',
      content: 'Walk-in patients are accepted based on doctor availability, but booking an advance appointment through our Telegram assistant is strongly recommended to avoid waiting.'
    }
  ];

  for (const item of knowledgeData) {
    const existing = await prisma.knowledgeItem.findFirst({
      where: { clinicId: clinic.id, question: item.question }
    });
    if (!existing) {
      await prisma.knowledgeItem.create({
        data: {
          clinicId: clinic.id,
          type: item.type,
          question: item.question,
          content: item.content,
          status: KnowledgeStatus.APPROVED,
          version: 1,
          approvedBy: 'SYSTEM_SEED',
          approvedAt: new Date()
        }
      });
    }
  }
  console.log(`✅ ${knowledgeData.length} Approved Knowledge Items seeded.`);

  // 4. Invite Code for Manager
  const inviteCodeStr = 'MANAGER1';
  const expiresAt = new Date();
  expiresAt.setDate(expiresAt.getDate() + 365);

  await prisma.inviteCode.upsert({
    where: { code: inviteCodeStr },
    update: { expiresAt },
    create: {
      clinicId: clinic.id,
      code: inviteCodeStr,
      role: Role.MANAGER,
      expiresAt
    }
  });
  console.log(`✅ Manager invite code seeded: ${inviteCodeStr}`);

  // 5. Second Demo Hospital: Apex Multi-Specialty Hospital
  const SECOND_CLINIC_ID = '55555555-5555-5555-5555-555555555555';
  const secondHospital = await prisma.clinic.upsert({
    where: { id: SECOND_CLINIC_ID },
    update: {},
    create: {
      id: SECOND_CLINIC_ID,
      name: 'Apex Multi-Specialty Hospital',
      address: '45 Tonk Road, Malviya Nagar, Jaipur, Rajasthan 302017',
      phone: '+91 98290 54321',
      email: 'desk@apexhospital.in',
      timezone: 'Asia/Kolkata',
      workingHours: {
        monday: { open: '08:00', close: '20:00' },
        tuesday: { open: '08:00', close: '20:00' },
        wednesday: { open: '08:00', close: '20:00' },
        thursday: { open: '08:00', close: '20:00' },
        friday: { open: '08:00', close: '20:00' },
        saturday: { open: '08:00', close: '20:00' },
        sunday: { open: '10:00', close: '14:00' }
      },
      isActive: true
    }
  });

  const apexDoctors = [
    {
      id: '66666666-6666-6666-6666-666666666666',
      name: 'Dr. Meera Nair',
      specialty: 'Orthopedics',
      consultationFee: 800
    },
    {
      id: '77777777-7777-7777-7777-777777777777',
      name: 'Dr. Arjun Singh',
      specialty: 'Pediatrics',
      consultationFee: 600
    }
  ];

  for (const doc of apexDoctors) {
    const doctor = await prisma.doctor.upsert({
      where: { id: doc.id },
      update: { name: doc.name, specialty: doc.specialty, consultationFee: doc.consultationFee },
      create: {
        id: doc.id,
        clinicId: secondHospital.id,
        name: doc.name,
        specialty: doc.specialty,
        consultationFee: doc.consultationFee,
        isActive: true
      }
    });
    for (let weekday = 1; weekday <= 6; weekday++) {
      const existingSchedule = await prisma.schedule.findFirst({
        where: { doctorId: doctor.id, weekday }
      });
      if (!existingSchedule) {
        await prisma.schedule.create({
          data: {
            id: `sched-${doc.id}-${weekday}`,
            doctorId: doctor.id,
            weekday,
            startTime: '09:00',
            endTime: '18:00',
            slotMinutes: 30
          }
        });
      }
    }
  }

  const apexKnowledge = [
    {
      type: KnowledgeType.TIMING,
      question: 'What are the hospital OPD timings?',
      content: 'Apex Multi-Specialty Hospital OPD is open Monday to Saturday from 08:00 AM to 08:00 PM, and Sundays 10:00 AM to 02:00 PM.'
    },
    {
      type: KnowledgeType.FEE,
      question: 'What are the consultation fees at Apex Hospital?',
      content: 'Orthopedics consultation is ₹800 and Pediatrics consultation is ₹600.'
    }
  ];

  for (const item of apexKnowledge) {
    const existing = await prisma.knowledgeItem.findFirst({
      where: { clinicId: secondHospital.id, question: item.question }
    });
    if (!existing) {
      await prisma.knowledgeItem.create({
        data: {
          clinicId: secondHospital.id,
          type: item.type,
          question: item.question,
          content: item.content,
          status: KnowledgeStatus.APPROVED,
          version: 1,
          approvedBy: 'SYSTEM_SEED',
          approvedAt: new Date()
        }
      });
    }
  }

  await prisma.inviteCode.upsert({
    where: { code: 'APEXMGR1' },
    update: { expiresAt },
    create: {
      clinicId: secondHospital.id,
      code: 'APEXMGR1',
      role: Role.MANAGER,
      expiresAt
    }
  });
  console.log(`✅ Second Hospital seeded: ${secondHospital.name} (Manager Invite: APEXMGR1)`);

  // 6. Ensure PostgreSQL partial unique index for active BOOKED slots
  await prisma.$executeRawUnsafe(`DROP INDEX IF EXISTS "appointments_doctorId_startsAt_key";`);
  await prisma.$executeRawUnsafe(`
    CREATE UNIQUE INDEX IF NOT EXISTS appointments_doctor_slot_booked_idx
    ON appointments ("doctorId", "startsAt")
    WHERE status = 'BOOKED';
  `);
  console.log('✅ Partial unique index appointments_doctor_slot_booked_idx verified.');

  console.log('🎉 Seeding completed successfully!');
}

if (require.main === module) {
  seed()
    .catch((e) => {
      console.error('❌ Seeding error:', e);
      process.exit(1);
    })
    .finally(async () => {
      await prisma.$disconnect();
    });
}

