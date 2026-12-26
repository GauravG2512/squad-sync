import React, { useState, useEffect, useRef } from 'react';
import { friendsApi } from '../../api/friendsApi';
import { squadsApi } from '../../api/squadsApi';
import { getAvatarSrc } from '../../api/client';
import { 
  Bell, 
  Check, 
  X, 
  UserPlus, 
  Shield, 
  CheckCircle2, 
  Loader2, 
  ArrowRight,
  MessageSquare
} from 'lucide-react';
import { playNotificationSound, triggerAppNotification } from '../../utils/audio';

// Fake samples that older versions saved in the browser
const OLD_SAMPLE_IDS = ['squad-inv-1', 'friend-acc-1', 'squad-req-1'];

export default function NotificationDropdown({ onNavigateTab }) {
  const [isOpen, setIsOpen] = useState(false);
  const [pendingRequests, setPendingRequests] = useState([]);
  const [activityNotifs, setActivityNotifs] = useState(() => {
    try {
      const saved = localStorage.getItem('squadsync_notifications');
      if (saved) return JSON.parse(saved).filter((n) => !OLD_SAMPLE_IDS.includes(n.id));
    } catch (_) {}
    return [];
  });
  const [actionLoadingId, setActionLoadingId] = useState(null);
  const dropdownRef = useRef(null);
  const isFirstLoadRef = useRef(true);
  const prevPendingCountRef = useRef(0);

  // Sync activity notifications to localStorage
  useEffect(() => {
    try {
      localStorage.setItem('squadsync_notifications', JSON.stringify(activityNotifs));
    } catch (_) {}
  }, [activityNotifs]);

  // Listen for real-time squad & app notifications to play sound & add to list
  useEffect(() => {
    const handleAppNotification = (e) => {
      playNotificationSound();
      if (e.detail) {
        setActivityNotifs((prev) => [e.detail, ...prev]);
      }
    };
    window.addEventListener('squadsync_notification', handleAppNotification);
    return () => window.removeEventListener('squadsync_notification', handleAppNotification);
  }, []);

  const fetchPending = async () => {
    try {
      const [friendRes, inviteRes] = await Promise.all([
        friendsApi.getPendingRequests(),
        squadsApi.getMyInvites(),
      ]);
      const arr = [
        ...(inviteRes?.data || []).map((i) => ({
          id: i.id,
          kind: 'squad',
          name: i.team_name,
          text: `${i.inviter_username} invited you (${i.game}, ${i.role})`,
        })),
        ...(friendRes?.data || []).map((r) => ({
          id: r.friendship_id,
          kind: 'friend',
          name: r.gamer_tag || r.username || 'Gamer',
          avatar_url: r.avatar_url,
          text: 'Wants to connect with you',
        })),
      ];
      if (!isFirstLoadRef.current && arr.length > prevPendingCountRef.current) {
        playNotificationSound();
      }
      isFirstLoadRef.current = false;
      prevPendingCountRef.current = arr.length;
      setPendingRequests(arr);
    } catch (err) {
      // Quiet fail if unauthenticated
    }
  };

  useEffect(() => {
    fetchPending();
    const interval = setInterval(fetchPending, 30000);
    return () => clearInterval(interval);
  }, []);

  // Close on outside click
  useEffect(() => {
    function handleClickOutside(event) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setIsOpen(false);
      }
    }
    if (isOpen) {
      document.addEventListener('mousedown', handleClickOutside);
    }
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, [isOpen]);

  const handleRespond = async (req, action, e) => {
    e.stopPropagation();
    setActionLoadingId(req.id);
    try {
      if (req.kind === 'squad') await squadsApi.respondToInvite(req.id, action);
      else await friendsApi.respondToRequest(req.id, action);
      if (action === 'ACCEPT') {
        triggerAppNotification({
          id: `acc-${Date.now()}`,
          type: req.kind === 'squad' ? 'squad_joined' : 'friend_accepted',
          title: req.kind === 'squad' ? 'Squad Joined' : 'Friend Connected',
          message: req.kind === 'squad' ? `You joined "${req.name}".` : 'You are now connected! Open chat to coordinate.',
          time: 'Just now',
          read: false,
        });
      }
    } catch (err) {
      alert(err.message || 'Could not send your answer.');
    } finally {
      setActionLoadingId(null);
      fetchPending();
    }
  };

  const handleMarkAllRead = () => {
    setActivityNotifs((prev) => prev.map((n) => ({ ...n, read: true })));
  };

  const unreadActivityCount = activityNotifs.filter((n) => !n.read).length;
  const totalBadgeCount = pendingRequests.length + unreadActivityCount;

  return (
    <div style={{ position: 'relative' }} ref={dropdownRef}>
      {/* BELL TRIGGER BUTTON */}
      <button
        type="button"
        onClick={() => {
          setIsOpen(!isOpen);
          if (!isOpen) fetchPending();
        }}
        title="Notifications"
        style={{
          position: 'relative',
          background: isOpen ? 'rgba(34, 211, 238, 0.15)' : 'rgba(255, 255, 255, 0.05)',
          border: isOpen ? '1px solid rgba(34, 211, 238, 0.4)' : '1px solid rgba(255, 255, 255, 0.1)',
          borderRadius: '10px',
          width: '38px',
          height: '38px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          cursor: 'pointer',
          color: isOpen ? '#22d3ee' : '#94a3b8',
          transition: 'all 0.2s',
        }}
      >
        <Bell size={18} />
        {totalBadgeCount > 0 && (
          <span style={{
            position: 'absolute',
            top: '-4px',
            right: '-4px',
            minWidth: '18px',
            height: '18px',
            padding: '0 4px',
            borderRadius: '9999px',
            background: 'linear-gradient(135deg, #f43f5e, #e11d48)',
            color: '#ffffff',
            fontSize: '10px',
            fontWeight: 700,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            border: '2px solid #060911',
            boxShadow: '0 0 8px rgba(244, 63, 94, 0.6)',
          }}>
            {totalBadgeCount}
          </span>
        )}
      </button>

      {/* DROPDOWN POPUP */}
      {isOpen && (
        <div style={{
          position: 'absolute',
          top: '48px',
          right: 0,
          width: '360px',
          maxWidth: 'calc(100vw - 32px)',
          background: 'rgba(10, 15, 29, 0.98)',
          backdropFilter: 'blur(20px)',
          border: '1px solid rgba(34, 211, 238, 0.3)',
          borderRadius: '16px',
          boxShadow: '0 20px 50px rgba(0, 0, 0, 0.8), 0 0 30px rgba(34, 211, 238, 0.12)',
          zIndex: 1200,
          overflow: 'hidden',
          textAlign: 'left',
          animation: 'fadeIn 0.15s ease-out',
        }}>
          {/* HEADER */}
          <div style={{
            padding: '14px 16px',
            borderBottom: '1px solid rgba(255, 255, 255, 0.08)',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            background: 'rgba(255, 255, 255, 0.02)',
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Bell size={15} color="#22d3ee" />
              <strong style={{ fontSize: '13px', color: '#ffffff', fontFamily: "'Space Grotesk', sans-serif" }}>
                Notifications & Squad Alerts
              </strong>
            </div>
            {totalBadgeCount > 0 ? (
              <button
                type="button"
                onClick={handleMarkAllRead}
                style={{
                  background: 'none',
                  border: 'none',
                  color: 'var(--cyan)',
                  fontSize: '11px',
                  fontWeight: 600,
                  cursor: 'pointer',
                  padding: 0,
                }}
              >
                Mark all read
              </button>
            ) : (
              <span style={{ fontSize: '11px', color: '#64748b' }}>All caught up</span>
            )}
          </div>

          {/* NOTIFICATION STREAM */}
          <div style={{ maxHeight: '380px', overflowY: 'auto', padding: '10px' }}>
            {/* INCOMING FRIEND REQUESTS AND SQUAD INVITATIONS */}
            {pendingRequests.length > 0 && (
              <div style={{ marginBottom: '12px' }}>
                <div style={{ padding: '4px 6px 8px', fontSize: '11px', color: '#64748b', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                  Pending Requests ({pendingRequests.length})
                </div>
                {pendingRequests.map((req) => {
                  const reqId = req.id;
                  const isProcessing = actionLoadingId === reqId;
                  const reqName = req.name;
                  const initials = reqName.substring(0, 2).toUpperCase();

                  return (
                    <div
                      key={reqId}
                      style={{
                        padding: '12px',
                        borderRadius: '12px',
                        background: 'rgba(255, 255, 255, 0.04)',
                        marginBottom: '8px',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: '10px',
                        border: '1px solid rgba(255, 255, 255, 0.08)',
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flex: 1, minWidth: 0 }}>
                        <div style={{
                          width: '36px',
                          height: '36px',
                          borderRadius: '10px',
                          background: 'linear-gradient(135deg, #22d3ee, #8b5cf6)',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          fontSize: '12px',
                          fontWeight: 700,
                          color: '#fff',
                          flexShrink: 0,
                          overflow: 'hidden',
                        }}>
                          {req.avatar_url ? (
                            <img src={getAvatarSrc(req.avatar_url)} alt={reqName} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
                          ) : (
                            initials
                          )}
                        </div>
                        <div style={{ overflow: 'hidden' }}>
                          <strong style={{ fontSize: '13px', color: '#ffffff', display: 'block', textOverflow: 'ellipsis', overflow: 'hidden', whiteSpace: 'nowrap' }}>
                            {reqName}
                          </strong>
                          <span style={{ fontSize: '11px', color: '#94a3b8' }}>
                            {req.text}
                          </span>
                        </div>
                      </div>

                      <div style={{ display: 'flex', gap: '6px', flexShrink: 0 }}>
                        {isProcessing ? (
                          <Loader2 size={16} className="animate-spin" color="#22d3ee" />
                        ) : (
                          <>
                            <button
                              type="button"
                              onClick={(e) => handleRespond(req, 'ACCEPT', e)}
                              title="Accept"
                              style={{
                                width: '30px',
                                height: '30px',
                                borderRadius: '8px',
                                background: '#10b981',
                                border: 'none',
                                color: '#ffffff',
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'center',
                                cursor: 'pointer',
                              }}
                            >
                              <Check size={14} />
                            </button>
                            <button
                              type="button"
                              onClick={(e) => handleRespond(req, 'REJECT', e)}
                              title="Decline"
                              style={{
                                width: '30px',
                                height: '30px',
                                borderRadius: '8px',
                                background: 'rgba(255, 255, 255, 0.06)',
                                border: '1px solid rgba(255, 255, 255, 0.12)',
                                color: '#94a3b8',
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'center',
                                cursor: 'pointer',
                              }}
                            >
                              <X size={14} />
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {/* SQUAD & FRIEND ACTIVITY NOTIFICATIONS */}
            <div>
              <div style={{ padding: '4px 6px 8px', fontSize: '11px', color: '#64748b', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                Squad & Match Activity
              </div>

              {activityNotifs.map((notif) => {
                const isUnread = !notif.read;
                const isSquad = notif.type.startsWith('squad_');
                const isAccepted = notif.type === 'friend_accepted';

                return (
                  <div
                    key={notif.id}
                    onClick={() => {
                      // Mark read on click
                      setActivityNotifs((prev) =>
                        prev.map((n) => (n.id === notif.id ? { ...n, read: true } : n))
                      );
                      if (isSquad && onNavigateTab) onNavigateTab('squads');
                      else if (isAccepted && onNavigateTab) onNavigateTab('friends');
                    }}
                    style={{
                      padding: '12px',
                      borderRadius: '12px',
                      background: isUnread ? 'rgba(34, 211, 238, 0.08)' : 'rgba(255, 255, 255, 0.03)',
                      border: isUnread ? '1px solid rgba(34, 211, 238, 0.3)' : '1px solid rgba(255, 255, 255, 0.05)',
                      marginBottom: '8px',
                      cursor: 'pointer',
                      transition: 'all 0.15s',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'flex-start', gap: '10px' }}>
                      <div style={{
                        width: '32px',
                        height: '32px',
                        borderRadius: '8px',
                        background: isAccepted
                          ? 'rgba(46, 213, 115, 0.2)'
                          : 'rgba(34, 211, 238, 0.2)',
                        border: isAccepted
                          ? '1px solid #2ed573'
                          : '1px solid #22d3ee',
                        color: isAccepted ? '#2ed573' : '#22d3ee',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        flexShrink: 0,
                      }}>
                        {isAccepted ? <CheckCircle2 size={16} /> : <Shield size={16} />}
                      </div>

                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <strong style={{ fontSize: '13px', color: '#ffffff' }}>
                            {notif.title}
                          </strong>
                          <span style={{ fontSize: '10px', color: '#64748b' }}>
                            {notif.time}
                          </span>
                        </div>
                        <p style={{ margin: '3px 0 0 0', fontSize: '12px', color: '#cbd5e1', lineHeight: 1.35 }}>
                          {notif.message}
                        </p>

                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* FOOTER */}
          <div style={{
            padding: '10px 16px',
            borderTop: '1px solid rgba(255, 255, 255, 0.08)',
            textAlign: 'center',
            background: 'rgba(255, 255, 255, 0.02)',
          }}>
            <button
              type="button"
              onClick={() => {
                setIsOpen(false);
                if (onNavigateTab) onNavigateTab('friends');
              }}
              style={{
                background: 'none',
                border: 'none',
                color: 'var(--cyan)',
                fontSize: '12px',
                fontWeight: 600,
                cursor: 'pointer',
                display: 'inline-flex',
                alignItems: 'center',
                gap: '4px',
              }}
            >
              <span>View Friends & Network Hub</span>
              <ArrowRight size={13} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
