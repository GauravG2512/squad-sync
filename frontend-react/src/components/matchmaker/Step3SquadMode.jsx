import React from 'react';
import { Crown } from 'lucide-react';
import { playSquadSelectSound } from '../../utils/audio';

export default function Step3SquadMode({ onSelectCreate, selectedGame }) {
  const handleCreateSquad = () => {
    playSquadSelectSound();
    if (onSelectCreate) onSelectCreate();
  };

  return (
    <div className="onboardingStep">
      <div style={{ textAlign: 'center', marginBottom: '32px' }}>
        <h2 className="sectionTitle" style={{ marginBottom: '8px' }}>
          STEP 3: SQUAD SETUP
        </h2>
        <p className="sectionSubtitle">
          Build a new squad for {selectedGame}.
        </p>
      </div>

      <div className="actionChoiceGrid" style={{ gridTemplateColumns: '1fr', maxWidth: '480px', margin: '0 auto' }}>
        {/* CREATE SQUAD CARD */}
        <div className="actionCard" onClick={handleCreateSquad}>
          <div className="actionIcon">
            <Crown size={28} />
          </div>
          <h3>Create New Squad</h3>
          <p>
            Form a brand new squad as Team Leader. AI will automatically curate free agent candidates
            that complement your Gamer DNA™ and eliminate tilt.
          </p>
          <button type="button" className="primaryBtn" style={{ marginTop: 'auto' }}>
            Build New Squad &rarr;
          </button>
        </div>
      </div>
    </div>
  );
}
