using UnityEngine ;
using UnityEngine.Playables ;


namespace DungeonModelMaster
{
	/// <summary>
	/// 確認用のシーンで、扉の開閉を繰り返す。Animator Controller を使わずに AnimationClip を再生する例を兼ねる。
	/// </summary>
	[RequireComponent( typeof( Animator ) )]
	public sealed class DoorLoop : MonoBehaviour
	{
		[SerializeField]
		private AnimationClip[]	m_clips ;

		[SerializeField]
		private float			m_interval = 1.0f ;

		private PlayableGraph	m_graph ;
		private int				m_index = -1 ;
		private float			m_remaining ;

		public void SetClips( AnimationClip[] clips )
		{
			m_clips = clips ;
		}

		private void OnEnable()
		{
			m_index		= -1 ;
			m_remaining	= m_interval ;
		}

		private void Update()
		{
			if( m_clips == null || m_clips.Length == 0 )
			{
				return ;
			}

			m_remaining -= Time.deltaTime ;

			if( m_remaining > 0 )
			{
				return ;
			}

			m_index = ( m_index + 1 ) % m_clips.Length ;
			Stop() ;
			AnimationPlayableUtilities.PlayClip( GetComponent<Animator>(), m_clips[ m_index ], out m_graph ) ;
			m_remaining = m_clips[ m_index ].length + m_interval ;
		}

		private void OnDisable()
		{
			Stop() ;
		}

		private void Stop()
		{
			if( m_graph.IsValid() )
			{
				m_graph.Destroy() ;
			}
		}
	}
}
